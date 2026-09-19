"""What a bind is checked against — the envelope half of
[BN5](docs/for-developers/modules/skills/features/bindings.md).

Binding a skill an agent could **never** run must fail when someone binds it,
not inside a run hours later with half the work done. The check is possible now
and was not before: it reads the **plan** a skill version draws, and a version
only owns one from M8 (building-engine/skills-draw-as-plans.md) — which is
exactly what [BN7](docs/for-developers/modules/skills/features/bindings.md) said
it was waiting on.

Lives in ``runtime`` for the reason every composition here does: it reads rows
from ``apps/skills`` **and** ``apps/task_plans``, and skills sits above plans in
the app order, so the package that needs both is the one above both
(migration-plan §3).

**One half, and it says so.** The lens half — refusing a skill whose plan needs
a participant the agent's guardrails deny — reads the agent's lens, which is
still only a run's (`lens-migration`). Until it lands, a bind is never refused
on grounds it did not check: every refusal carries ``checked`` and
``not_checked``, so the surface can state which checks ran rather than implying
both did.

What is deliberately **not** checked here:

* **A narrower world at run time.** A Todo may always narrow further than its
  agent ([GV6](docs/for-developers/modules/govern/spec.md)); that is *cannot
  answer — outside the lens*, and widening recovers it.
* **A spawn's roster.** A child's bindings are named at spawn, inside a run
  ([BN4](docs/for-developers/modules/skills/features/bindings.md)) — refusing
  there would manufacture the 3am failure this check exists to prevent, and
  nobody typed it to be told. The child's narrowed envelope still refuses the
  *call* at dispatch, and an offer nothing calls costs a prompt, not an answer.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.agents.envelope import Envelope
from invana.apps.agents.querysets import AgentQuerySet
from invana.apps.skills.models import Skill
from invana.apps.task_plans.models import TaskForm
from invana.apps.task_plans.querysets import TaskPlanQuerySet
from invana.core.errors import ConflictError
from invana.runtime.catalogue import CATALOGUE

#: The checks this build actually runs, and the ones it does not. Sent on every
#: refusal (BN7) — a half-built check that says so beats one that silently
#: passes.
CHECKED: tuple[str, ...] = ("envelope",)
NOT_CHECKED: tuple[str, ...] = ("lens",)


class SkillBindManager:
    """Stateless. The session is the first argument of every method."""

    agents = AgentQuerySet()
    plans = TaskPlanQuerySet()

    async def envelope_check(
        self,
        session: AsyncSession,
        *,
        skill: Skill,
        agent_id: str,
        agent_name: str,
    ) -> None:
        """Refuse a skill whose plan names a callable this agent may not call.

        A :class:`~invana.apps.skills.managers.binding.BindCheck`, so it raises
        rather than returning a verdict.

        Two cases pass without a check, and for the same reason — there is
        nothing to read, so there is nothing to refuse:

        * the skill has **no published version**, so nothing is offered it yet
          and the plan a run would read does not exist
          ([SK21](docs/for-developers/modules/skills/features/authoring-a-skill.md));
        * the agent has **no envelope at all**, which is not a narrow agent but
          an unconfigured one.

        ``form: human`` nodes are skipped: a person is not something the
        envelope ceilings ([SK15](docs/for-developers/modules/skills/features/authoring-a-skill.md)),
        which is what keeps the universal fallback bindable everywhere.
        """
        version = skill.current_version
        if version is None:
            return

        agent = await self.agents.get(session, agent_id)
        if agent is None or not agent.workflow_spec:
            return
        envelope = Envelope.from_spec(agent.workflow_spec, budget=agent.effective_budget)
        if not envelope.allow:
            return

        tasks = await self.plans.tasks_for(session, plan_id=version.plan_id)
        for task in tasks:
            if task.form == TaskForm.human.value or not task.step_key:
                continue
            if task.step_key in envelope.allow:
                continue
            entry = CATALOGUE.get(task.step_key)
            bound = entry.bound.value if entry is not None else "unknown"
            raise ConflictError(
                {
                    "error": "skill_binding_refused",
                    "check": "envelope",
                    "skill_id": skill.id,
                    "skill_version_id": version.id,
                    "agent_id": agent_id,
                    "step_key": task.step_key,
                    "bound": bound,
                    "checked": list(CHECKED),
                    "not_checked": list(NOT_CHECKED),
                    "message": (
                        f"'{skill.name}' draws a plan that names '{task.step_key}', which is "
                        f"bound: {bound}, and {agent_name}'s envelope does not allow it. "
                        f"Binding it would produce a skill that refuses on that step, inside a run."
                    ),
                }
            )
