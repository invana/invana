"""Drawing a playbook: one candidate, two, none — and the sentence that is not
an instruction (docs/for-developers/modules/skills/features/authoring-a-skill.md SK24).

The model's half is its own; what is tested here is the part that must be
**counted rather than judged**, and what it writes.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.envelope import Envelope
from invana.apps.graphs.models import Graph
from invana.apps.llm.draft import Candidate, DraftedPlaybook, DraftedSentence
from invana.apps.skills.managers import SkillManager
from invana.apps.skills.schemas import SkillCreate
from invana.core.auth.models import User
from invana.runtime.managers import SkillDraftManager
from invana.runtime.planning import resolve_plan

pytestmark = pytest.mark.asyncio

skills = SkillManager()
drafts = SkillDraftManager()

ENVELOPE = Envelope.from_spec(
    {"allow": ["translate_thought", "validate_query", "execute_graph_query", "shape_for_canvas"]}
)


def _drafted(*sentences: DraftedSentence) -> DraftedPlaybook:
    return DraftedPlaybook(sentences=list(sentences))


async def _draft_of(session: AsyncSession, graph: Graph, user: User, name: str, content: str):
    skill = await drafts.create(
        session,
        graph_id=graph.id,
        payload=SkillCreate(name=name, content=content),
        actor_id=user.id,
    )
    return skill, await drafts.ensure_draft(session, skill=skill)


async def test_one_reading_is_a_step_none_is_a_person_and_prose_is_unmapped(
    session: AsyncSession, graph: Graph, user: User
) -> None:
    skill, draft = await _draft_of(session, graph, user, "Chase", "…")
    drafted = _drafted(
        DraftedSentence(
            span="Turn the question into a query.",
            kind="step",
            candidates=(Candidate(task="translate_thought", label="Understand"),),
        ),
        DraftedSentence(span="Telephone the supplier.", kind="step", candidates=()),
        DraftedSentence(span="Be concise.", kind="not_an_instruction"),
    )

    out = await drafts.apply_drawing(
        session, version_id=draft.id, drafted=drafted, envelope=ENVELOPE, validate=resolve_plan
    )

    assert out.rejected is None
    assert out.output["steps"] == 2
    assert out.output["unmapped"] == ["Be concise."]

    plan = await drafts.plan_read(session, version=draft)
    assert [(n.task, n.layer) for n in plan.nodes] == [("translate_thought", "llm"), ("", "human")]
    # Every node names the sentence it came from (C11).
    assert plan.nodes[0].source_span == "Turn the question into a query."
    assert plan.nodes[1].source_span == "Telephone the supplier."
    # It was drawn, so the plan is the planner's until someone edits it (SK7).
    assert plan.origin == "generated"


async def test_two_readings_stop_and_ask_and_the_answer_is_not_asked_again(
    session: AsyncSession, graph: Graph, user: User
) -> None:
    skill, draft = await _draft_of(session, graph, user, "Ambiguous", "…")
    ambiguous = DraftedSentence(
        span="Check it before it runs.",
        kind="step",
        candidates=(
            Candidate(task="validate_query", label="Validate", why="check the query is read-only"),
            Candidate(task="shape_for_canvas", label="Project", why="check what the canvas gets"),
        ),
    )

    asked = await drafts.apply_drawing(
        session, version_id=draft.id, drafted=_drafted(ambiguous), envelope=ENVELOPE, validate=resolve_plan
    )

    assert asked.output["steps"] == 0, "nothing is written until it is answered (C10)"
    assert asked.output["span"] == "Check it before it runs."
    assert asked.output["options"] == ["validate_query", "shape_for_canvas"]
    plan = await drafts.plan_read(session, version=draft)
    assert len(plan.nodes) == 1 and plan.nodes[0].form == "human", "the draft still has its one node"

    read = await drafts.answer(
        session,
        skill=skill,
        clarification_id=asked.output["clarification_id"],
        answer="validate_query",
        actor_id=user.id,
    )
    assert read.open_clarification is None

    # The redraw reads the answer rather than asking again (SK11).
    subject = await drafts.drawing(session, version_id=draft.id)
    assert subject.answered == {"Check it before it runs.": "validate_query"}
    again = await drafts.apply_drawing(
        session, version_id=draft.id, drafted=_drafted(ambiguous), envelope=ENVELOPE, validate=resolve_plan
    )
    assert again.output["steps"] == 1
    plan = await drafts.plan_read(session, version=draft)
    assert [n.task for n in plan.nodes] == ["validate_query"]


async def test_a_step_the_envelope_forbids_is_rejected_rather_than_written(
    session: AsyncSession, graph: Graph, user: User
) -> None:
    _skill, draft = await _draft_of(session, graph, user, "Forbidden", "…")
    drafted = _drafted(
        DraftedSentence(
            span="Write the answer back into the graph.",
            kind="step",
            candidates=(Candidate(task="write_graph", label="Write"),),
        )
    )

    out = await drafts.apply_drawing(
        session, version_id=draft.id, drafted=drafted, envelope=ENVELOPE, validate=resolve_plan
    )

    assert out.rejected, "a plan the envelope forbids is refused before a row is written"
    plan = await drafts.plan_read(session, version=draft)
    assert len(plan.nodes) == 1 and plan.nodes[0].form == "human"
