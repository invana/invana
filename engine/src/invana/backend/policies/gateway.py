"""The gateway: the one path every step of a run takes before it reaches an LLM, a tool, a query or a file.

One ``Gateway`` serves one run (an assistant turn, an agent's run, or an API call with no agent). Each step is
written as a ``run_steps`` row before it is sent, with one ``step_fields`` row per field it carries and the text it
sends, encrypted; a step that cannot be written is refused (``access.log_unavailable``). An agent's step needs a
job and its destination a cap, else it is refused and the refusal is a step too. A run for the person's own outside
client (``outside``: MCP) has no cap: its job alone limits what it gets, and its steps count as Cloud::

    gate = Gateway(database, box, user_id=me.id, agent_id=agent.id, graph=graph, session_id=s.id, turn_n=3)
    reach = await gate.reach(provider)                    # job, cap and people, resolved for this destination
    step = await gate.open(StepKind.LLM, provider, "qwen2.5", fields={"Care.Patient.name": Level.METADATA_ONLY},
                           text=prompt)
    ...                                                   # send it
    await gate.settle(step, StepState.SENT, tokens_in=812, tokens_out=64, took_ms=930.0)

A Masked value is sent as a stand-in (``PERSON_NAME_1``), one per value per session, kept encrypted in
``stand_ins`` with its field and swapped back in the answer for the person, after the full answer. The leak check
refuses a step whose text holds a real value the session has a stand-in for::

    token = gate.stand_ins.token("Care.Person.name", "Aisha Khan")  # PERSON_NAME_1, the same all session
    answer, flagged = gate.stand_ins.swap_back(text)      # real values back; unknown or altered stand-ins flagged
    args = gate.stand_ins.swap_in(text, readable)          # real values in, for the fields ``readable`` lets through

Once a query has sent the LLM a Readable value of a field (``settle(..., values=)``), every later LLM or tool step
of the session must be allowed that field Readable too, else it is refused ``access.field``. The values themselves
(``settle(..., readable=)``) are kept encrypted with the query's text, so a later step that carries one names its
field, in the session or in a fork that reads the turn::

    gate.read_in("Dublin to London", readable)             # {"Air.Airport.name": set()}, sent as Readable before

A file step names its store as the destination; a read is checked against the LLM it goes to (``via``). Once a
session has read a file, every later LLM or tool step in it must be allowed to read that path too, else it is refused
``access.path`` on the side that holds it back, and so is a write to a path any cap of the person's reads while it
does not read a file the session has read::

    step = await gate.open(StepKind.FILE_READ, store, "cases/a.md", via=provider)
    await gate.settle(step, StepState.SENT)              # the session now holds cases/a.md
    await gate.open(StepKind.FILE_WRITE, store, "shared/a.md")  # refused when a cap reads shared/* but not cases/*

``step_fields`` is partitioned by day: ``ensure_partitions`` makes the coming days' partitions and
``drop_old_partitions`` drops the days past their keep, both from the daily sweep.
"""

import hashlib
import hmac
import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.connections import Connection
from invana.backend.core.db import Database
from invana.backend.core.errors import PermissionDenied, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.compiled import FileAccess, Reach, compile_reach, load_policy
from invana.backend.policies.destinations import is_private, private_networks
from invana.backend.policies.errors import (
    FieldRefused,
    Leak,
    LogUnavailable,
    NoCap,
    NoJob,
    PathRefused,
    Refused,
    ToolDenied,
)
from invana.backend.policies.models import (
    AttachedAs,
    Level,
    PolicyAttachment,
    RunStep,
    StandIn,
    StepField,
    StepFieldDaily,
    StepKind,
    StepState,
    StepText,
)

log = get_logger(__name__)

STAND_IN = re.compile(r"\b([A-Z][A-Z0-9_]*)_(\d+)\b")
SENDS = frozenset({StepKind.LLM, StepKind.TOOL})  # steps that leave the engine for a destination


def _today() -> date:
    return datetime.now(UTC).date()


def _held(value: str) -> bool:
    """Whether ``value`` is one a stand-in hides: a real value of two characters or more."""
    return len(value) > 1


def _word(value: str) -> re.Pattern[str]:
    """``value`` as a whole word, so ``42`` is not found inside ``1427``."""
    return re.compile(rf"(?<!\w){re.escape(value)}(?!\w)")


def _refusing_cap(refused: Refused | None) -> uuid.UUID | None:
    """The cap that ``refused`` the step, whatever kind of step it is; None when a cap did not, or none is attached."""
    if refused is None or refused.extra.get("side") != "cap" or "policy_id" not in refused.extra:
        return None
    return uuid.UUID(refused.extra["policy_id"])


def stand_in_kind(target: str) -> str:
    """A field's stand-in name, its type and field upper-snake: ``Air.Passenger.fullName`` → ``PASSENGER_FULL_NAME``."""
    type_name, prop = target.split(".")[-2:]
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", f"{type_name}_{prop}")
    return re.sub(r"[^A-Za-z0-9]+", "_", words).strip("_").upper()


@dataclass
class StandIns:
    """One session's stand-ins: a token per value, the same for the whole session; the values stay here."""

    box: SecretBox
    key: bytes
    session_id: uuid.UUID | None
    values: dict[str, str] = field(default_factory=dict)  # token → what it swaps back to
    targets: dict[str, str] = field(default_factory=dict)  # token → Model.Type.field
    tokens: dict[str, str] = field(default_factory=dict)  # digest → token
    digests: dict[str, str] = field(default_factory=dict)  # token → digest
    new: list[str] = field(default_factory=list)  # tokens made in this run, not yet saved

    def _digest(self, value: str) -> str:
        return hmac.new(self.key, f"{self.session_id}:{value}".encode(), hashlib.sha256).hexdigest()

    async def load(self, session: AsyncSession) -> None:
        """Read the session's stand-ins saved by earlier runs."""
        if self.session_id is None:
            return
        for row in await session.scalars(select(StandIn).where(StandIn.session_id == self.session_id)):
            self.values[row.token] = self.box.decrypt(row.value)["value"]
            self.targets[row.token], self.digests[row.token] = row.target, row.digest
            self.tokens[row.digest] = row.token

    def token(self, target: str, value: str) -> str:
        """The stand-in for ``value`` of ``target``: its own if it has one, else the next ``TYPE_FIELD_n``."""
        digest = self._digest(value)
        if (found := self.tokens.get(digest)) is not None:
            return found
        kind = stand_in_kind(target)
        n = 1 + sum(1 for t in self.targets if t.rsplit("_", 1)[0] == kind)
        made = f"{kind}_{n}"
        self.values[made], self.targets[made], self.tokens[digest], self.digests[made] = value, target, made, digest
        self.new.append(made)
        return made

    async def save(self, session: AsyncSession) -> None:
        """Write the stand-ins made in this run."""
        if self.session_id is None or not self.new:
            self.new.clear()
            return
        rows = [
            {
                "session_id": self.session_id,
                "token": t,
                "target": self.targets[t],
                "digest": self.digests[t],
                "value": self.box.encrypt({"value": self.values[t]}),
            }
            for t in self.new
        ]
        await session.execute(insert(StandIn).values(rows).on_conflict_do_nothing())
        self.new.clear()

    def leaked(self, sent: str) -> str | None:
        """A stand-in whose real value is in ``sent``; None when none is."""
        return next((t for t, v in self.values.items() if _held(v) and _word(v).search(sent)), None)

    def swap_back(self, answer: str) -> tuple[str, list[str]]:
        """``answer`` with each stand-in swapped for its value, and the stand-ins the map does not hold, flagged."""
        flagged: list[str] = []

        def back(match: re.Match[str]) -> str:
            token = match.group(0)
            if token in self.values:
                return self.values[token]
            if any(t.startswith(f"{match.group(1)}_") for t in self.values):
                flagged.append(token)  # looks like one of ours, but this session never made it
            return token

        return STAND_IN.sub(back, answer), flagged

    def swap_out(self, text: str) -> str:
        """``text`` with each value the session holds a stand-in for swapped for it, longest first: an earlier
        answer, swapped back for the person, goes to the LLM again as it was sent."""
        for token, value in sorted(self.values.items(), key=lambda tv: -len(tv[1])):
            if _held(value):
                text = _word(value).sub(token, text)
        return text

    def swap_in(self, text: str, allowed: Callable[[str], bool]) -> str:
        """``text`` with each stand-in whose field ``allowed`` lets through swapped for its real value; the rest
        stay."""

        def into(match: re.Match[str]) -> str:
            token = match.group(0)
            value = self.values.get(token)
            return value if value is not None and allowed(self.targets[token]) else token

        return STAND_IN.sub(into, text)

    def known_in(self, text: str) -> set[str]:
        """The session's own stand-ins that ``text`` holds."""
        return {m.group(0) for m in STAND_IN.finditer(text) if m.group(0) in self.values}

    def opened(self, text: str) -> tuple[str, list[tuple[int, int, str]]]:
        """``text`` with every stand-in of the session swapped for its real value, and where each one's value starts
        and ends in it, in order. For looking only: it is never sent."""
        real, spans, at = "", [], 0
        for match in STAND_IN.finditer(text):
            token = match.group(0)
            if token in self.values:
                real += text[at : match.start()]
                spans.append((len(real), len(real) + len(self.values[token]), token))
                real, at = real + self.values[token], match.end()
        return real + text[at:], spans


class Gateway:
    """The steps of one run, each checked and written before it is sent."""

    def __init__(
        self,
        database: Database,
        box: SecretBox,
        key: str,
        *,
        user_id: uuid.UUID,
        agent_id: uuid.UUID | None,
        graph: Graph | None,
        session_id: uuid.UUID | None = None,
        turn_n: int | None = None,
        board_id: uuid.UUID | None = None,
        outside: bool = False,
    ) -> None:
        self.database = database
        self.box = box
        self.user_id = user_id
        self.agent_id = agent_id
        self.graph = graph
        self.session_id = session_id
        self.turn_n = turn_n
        self.board_id = board_id
        self.outside = outside  # an outside client, the person's own: no cap limits it, every step counts as Cloud
        self.stand_ins = StandIns(box, key.encode(), session_id)
        self._reaches: dict[uuid.UUID | None, Reach] = {}
        self._private: dict[uuid.UUID, bool] = {}
        self._fields: dict[uuid.UUID, tuple[uuid.UUID | None, dict[str, Level]]] = {}  # open steps' fields
        self._reading: dict[uuid.UUID, tuple[uuid.UUID, str]] = {}  # open file reads: the store and the path
        self.read: set[tuple[uuid.UUID, str]] = set()  # every file this session has read: the store and the path
        self.held: set[str] = set()  # every field this session was sent a Readable value of: Model.Type.field
        self.readable: dict[str, set[str]] = {}  # Model.Type.field → the Readable values this session was sent of it
        self.sent_stand_ins: dict[str, int] = {}  # Model.Type.field → the stand-ins this run's queries answered

    async def begin(self) -> None:
        """Read the session's stand-ins, the files it has read and the Readable values it was sent; call once before
        the first step."""
        async with self.database.session() as session:
            await self.stand_ins.load(session)
            if self.session_id is not None:
                found = await session.execute(
                    select(RunStep.connection_id, RunStep.name).where(
                        RunStep.session_id == self.session_id,
                        RunStep.kind == StepKind.FILE_READ,
                        RunStep.state == StepState.SENT,
                        RunStep.rows.is_(None),  # a list answers its files in rows; only a read holds a file
                        RunStep.connection_id.is_not(None),
                    )
                )
                self.read |= {(c, n) for c, n in found}
                held = await session.scalars(
                    select(StepField.target)
                    .join(RunStep, RunStep.id == StepField.step_id)
                    .where(
                        RunStep.session_id == self.session_id,
                        RunStep.kind == StepKind.QUERY,
                        RunStep.state == StepState.SENT,
                        StepField.level == Level.READABLE,
                    )
                )
                self.held |= set(held)
                await self._load_readable(session)

    async def _load_readable(self, session: AsyncSession) -> None:
        """Read the Readable values the session's queries sent, and for a fork those of the turns it reads of the
        conversations above it, whose answers its LLM is sent."""
        from invana.backend.ai.sessions import Session, inherited  # noqa: PLC0415 — the assistant imports the gateway

        row = await session.get(Session, self.session_id)
        above = [(t.session_id, t.n) for t in await inherited(session, row)] if row is not None else []
        queries = await session.scalars(
            select(StepText.text)
            .join(RunStep, RunStep.id == StepText.step_id)
            .where(
                or_(
                    RunStep.session_id == self.session_id,
                    tuple_(RunStep.session_id, RunStep.turn_n).in_(above),
                ),
                RunStep.kind == StepKind.QUERY,
                RunStep.state == StepState.SENT,
            )
        )
        for kept in queries:
            self._hold(json.loads(self.box.decrypt(kept).get("readable", "{}")))

    def _hold(self, readable: dict[str, list[str]]) -> None:
        for target, values in readable.items():
            self.readable.setdefault(target, set()).update(v for v in values if _held(v))

    def read_in(self, text: str, allowed: Callable[[str], bool]) -> dict[str, set[str]]:
        """The fields whose value ``text`` holds as a whole word, of those this session was sent as Readable; every
        such field when several share the value. A value of one character is not looked for.

        A value the LLM was sent with a stand-in inside it is found too. Each field comes with the stand-ins that are
        all that is left of its value where ``allowed`` lets no other field's stand-in through; none when any of the
        value goes as it is."""
        real, spans = self.stand_ins.opened(text)
        found: dict[str, set[str]] = {}
        for target, values in self.readable.items():
            for value in values:
                if value not in real:
                    continue
                for match in _word(value).finditer(real):
                    start, end = match.span()
                    inside = [s for s in spans if s[0] < end and s[1] > start]
                    if any(s[0] < start or s[1] > end for s in inside):
                        continue  # only a part of a stand-in's value: the LLM wrote the stand-in, not this
                    kept, left, at = set(), "", start
                    for first, last, token in inside:
                        if not allowed(self.stand_ins.targets[token]):
                            kept.add(token)
                            left, at = left + real[at:first], last
                    goes_real = not kept or any(c.isalnum() for c in left + real[at:end])
                    if goes_real or found.get(target) == set():
                        found[target] = set()
                    else:
                        found.setdefault(target, set()).update(kept)
        return found

    def on(self, graph: Graph) -> None:
        """Read on ``graph`` from now on: a run with no Graph of its own reads on the one a tool names, one a turn."""
        if self.graph is not None and self.graph.id != graph.id:
            raise ValidationFailed(f"This turn reads {self.graph.name}; ask about {graph.name} in a new question.")
        if self.graph is None:
            self.graph = graph
            self._reaches.clear()

    async def reach(self, destination: Connection | None) -> Reach:
        """What this run's agent may carry to ``destination`` (None: the engine itself, for a query)."""
        key = destination.id if destination else None
        if key not in self._reaches:
            async with self.database.session() as session:
                self._reaches[key] = found = await compile_reach(
                    session, agent_id=self.agent_id, destination=destination, graph=self.graph
                )
                if self.outside:
                    found.cap_view = found.job_view  # the job alone limits what the person's own client gets
                if destination is not None:
                    self._private[destination.id] = await is_private(destination, await private_networks(session))
        return self._reaches[key]

    async def open(
        self,
        kind: StepKind,
        destination: Connection | None,
        name: str,
        *,
        fields: dict[str, Level] | None = None,
        stand_ins: dict[str, int] | None = None,
        sent: str = "",
        beside: str = "",
        via: Connection | None = None,
    ) -> uuid.UUID:
        """Check the step and write it as ``open``; refused steps are written as ``refused`` and raised. ``beside``:
        what goes with ``sent`` and is kept with it, but is not part of the leak check: the tools an LLM is offered,
        whose words are the tools' own and may match a value by chance. ``via``: the LLM a file read goes to, whose
        cap and label the step takes."""
        reach = await self.reach(via or destination)
        if self.agent_id is not None and reach.job is None:
            await self._refuse(
                kind, destination, name, NoJob("This agent has no job, so it sees nothing."), sent, via=via
            )
        if (
            kind in SENDS
            and destination is not None
            and reach.cap is None
            and (self.agent_id is not None or fields)  # with no agent, only the person's own words go uncapped
        ):
            await self._refuse(
                kind,
                destination,
                name,
                NoCap(f"{destination.name} has no cap, so nothing is sent there.", connection_id=destination.id),
                sent,
            )
        if kind in SENDS and destination is not None:
            await self._held_files(kind, destination, name, reach, sent)
            await self._held_fields(kind, destination, name, reach, sent)
        if kind is StepKind.FILE_WRITE and destination is not None and self.read:
            await self._spread_files(destination, name)
        if (token := self.stand_ins.leaked(sent)) is not None:
            await self._refuse(
                kind, destination, name, Leak(f"The step holds the real value behind {token}; it is not sent.")
            )
        step_id = await self._write(
            kind, destination, name, reach, fields or {}, stand_ins or {}, sent, beside=beside, via=via
        )
        if kind is StepKind.FILE_READ and destination is not None:
            self._reading[step_id] = (destination.id, name)
        return step_id

    async def carry(
        self,
        step_id: uuid.UUID,
        destination: Connection,
        fields: dict[str, Level],
        stand_ins: dict[str, int],
        sent: str,
    ) -> None:
        """Write on an open step, before it is sent, the ``fields`` it carries to ``destination`` and ``sent``, the
        text as it leaves: real values in place of the stand-ins ``destination`` may read. ``stand_ins``: how many
        stand-ins each field goes as. ``access.log_unavailable`` when it cannot be written."""
        text_row = insert(StepText).values(
            step_id=step_id, session_id=self.session_id, text=self.box.encrypt({"text": sent})
        )
        try:
            async with self.database.session() as session:
                await session.execute(insert(StepField).values(self._field_rows(step_id, fields, stand_ins)))
                await session.execute(
                    text_row.on_conflict_do_update(index_elements=["step_id"], set_={"text": text_row.excluded.text})
                )
        except SQLAlchemyError as error:
            log.warning("step_not_written", error=type(error).__name__)
            raise LogUnavailable("The step could not be written, so it was not sent.") from error
        self._fields[step_id] = (destination.id, fields)

    def _field_rows(
        self, step_id: uuid.UUID, fields: dict[str, Level], stand_ins: dict[str, int]
    ) -> list[dict[str, object]]:
        """A ``step_fields`` row for each of ``fields`` on ``step_id``, today."""
        return [
            {
                "step_id": step_id,
                "day": _today(),
                "target": t,
                "graph_id": self.graph.id if self.graph else None,
                "level": lv,
                "stand_ins": stand_ins.get(t, 0),
            }
            for t, lv in fields.items()
        ]

    async def _held_files(self, kind: StepKind, destination: Connection, name: str, reach: Reach, sent: str) -> None:
        """Refuse a step to a destination that may not read a file this session has read: the LLM holds its text."""
        for store_id, path in sorted(self.read, key=str):
            found = reach.path(store_id, path)
            if found.access is FileAccess.NONE:
                error = PathRefused(
                    f"This conversation has read {path}, and {destination.name} may not read it, so nothing more is "
                    "sent there.",
                    **reach.blame("job" if found.limited_by == "job" else "cap"),
                    target=path,
                )
                await self._refuse(kind, destination, name, error, sent)

    async def _held_fields(self, kind: StepKind, destination: Connection, name: str, reach: Reach, sent: str) -> None:
        """Refuse a step to a destination that may not read a field this session was sent the value of: the LLM holds
        it."""
        for target in sorted(self.held):
            type_name, prop = target.rsplit(".", 1)
            found = reach.field(type_name, prop)
            if found.level is not Level.READABLE:
                error = FieldRefused(
                    f"This conversation was sent {target}, and {destination.name} may not read it, so nothing more is "
                    "sent there.",
                    **reach.blame("job" if found.limited_by == "job" else "cap"),
                    target=target,
                )
                await self._refuse(kind, destination, name, error, sent)

    async def _spread_files(self, store: Connection, path: str) -> None:
        """Refuse a write that a cap of the person's would read but a file this session has read it would not: the
        written text may carry that file's."""
        async with self.database.session() as session:
            caps = (
                await session.execute(
                    select(PolicyAttachment.policy_id, Connection.name)
                    .join(Connection, Connection.id == PolicyAttachment.connection_id)
                    .where(Connection.owner_id == self.user_id, PolicyAttachment.kind == AttachedAs.CAP)
                    .order_by(Connection.name)
                )
            ).all()
            policies = [(await load_policy(session, policy_id), reader) for policy_id, reader in caps]
        for cap, reader in policies:
            if cap is None or cap.path(store.id, path) is FileAccess.NONE:
                continue
            for store_id, held in sorted(self.read, key=str):
                if cap.path(store_id, held) is FileAccess.NONE:
                    error = PathRefused(
                        f"This conversation has read {held}, and {reader} may read {path} but not {held}, so {path} "
                        "is not written.",
                        side="cap",
                        policy_id=cap.id,
                        policy=cap.name,
                        target=held,
                    )
                    await self._refuse(StepKind.FILE_WRITE, store, path, error)

    async def _write(
        self,
        kind: StepKind,
        destination: Connection | None,
        name: str,
        reach: Reach,
        fields: dict[str, Level],
        stand_ins: dict[str, int],
        sent: str,
        *,
        beside: str = "",
        refused: Refused | None = None,
        via: Connection | None = None,
        rows: int | None = None,
    ) -> uuid.UUID:
        step_id = uuid.uuid7()
        try:
            async with self.database.session() as session:
                session.add(
                    RunStep(
                        id=step_id,
                        session_id=self.session_id,
                        turn_n=self.turn_n,
                        board_id=self.board_id,
                        user_id=self.user_id,
                        agent_id=self.agent_id,
                        graph_id=self.graph.id if self.graph else None,
                        kind=kind,
                        connection_id=destination.id if destination else None,
                        name=name,
                        job_policy_id=reach.job.id if reach.job else None,
                        cap_policy_id=_refusing_cap(refused) or (reach.cap.id if reach.cap else None),
                        private=False
                        if self.outside
                        else self._private.get((via or destination).id)
                        if destination
                        else None,
                        state=StepState.REFUSED if refused else StepState.OPEN,
                        refusal=refused.code if refused else None,
                        refusal_detail={"detail": refused.detail, **refused.extra} if refused else None,
                        rows=rows,
                    )
                )
                await session.flush()
                if fields:
                    await session.execute(insert(StepField).values(self._field_rows(step_id, fields, stand_ins)))
                if sent:
                    kept = self.box.encrypt({"text": sent, **({"beside": beside} if beside else {})})
                    session.add(StepText(step_id=step_id, session_id=self.session_id, text=kept))
                await self._save_stand_ins(session)
        except SQLAlchemyError as error:
            log.warning("step_not_written", error=str(error))
            raise LogUnavailable("The step could not be written, so it was not sent.") from error
        self._fields[step_id] = (destination.id if destination else None, fields)
        return step_id

    async def _save_stand_ins(self, session: AsyncSession) -> None:
        """Save the stand-ins made since the last step, but none of a turn whose conversation was cleared while it ran.

        The turn's row is locked until ``session`` commits, so a clear that runs at the same time either is seen here
        or waits, and then removes what was saved.
        """
        from invana.backend.ai.sessions import Turn  # noqa: PLC0415 — the assistant imports the gateway

        if self.stand_ins.new and self.turn_n is not None:
            question = await session.scalar(
                select(Turn.question)
                .where(Turn.session_id == self.session_id, Turn.n == self.turn_n)
                .with_for_update(read=True)
            )
            if question == "":  # cleared
                self.stand_ins.new.clear()
        await self.stand_ins.save(session)

    async def _refuse(
        self,
        kind: StepKind,
        destination: Connection | None,
        name: str,
        error: Refused,
        sent: str = "",
        *,
        via: Connection | None = None,
    ) -> None:
        await self.record_refusal(kind, destination, name, error, sent, via=via)
        raise error

    async def record_refusal(
        self,
        kind: StepKind,
        destination: Connection | None,
        name: str,
        error: Refused,
        sent: str = "",
        *,
        via: Connection | None = None,
        rows: int | None = None,
    ) -> None:
        """Write ``error`` as a refused step without raising it: part of a call was refused, and the rest goes on.
        ``rows``: 0 for a listing, which tells a refused folder from a refused file."""
        reach = await self.reach(via or destination)
        if not error.extra.get("side"):
            side = {"access.no_job": "job", "access.no_cap": "cap"}.get(error.code)
            blamed = reach.blame("cap" if side == "cap" else "job")
            error.extra |= {k: str(v) for k, v in (blamed | {"side": side}).items() if v}
        await self._write(kind, destination, name, reach, {}, {}, sent, refused=error, via=via, rows=rows)
        error.recorded = True

    async def refuse(
        self,
        kind: StepKind,
        destination: Connection | None,
        name: str,
        error: Refused,
        sent: str = "",
        *,
        via: Connection | None = None,
    ) -> None:
        """Write ``error`` as a refused step, with what it tried to send, then raise it."""
        await self._refuse(kind, destination, name, error, sent, via=via)

    async def switched_off(
        self, step_id: uuid.UUID, error: PermissionDenied, destination: Connection, name: str, *, took_ms: float
    ) -> None:
        """Close as refused an open step that the connection's switches stopped before it was sent."""
        refused = ToolDenied(
            error.detail, side="settings", target=f"{destination.name}.{name}", connection_id=destination.id
        )
        await self.settle(step_id, StepState.REFUSED, took_ms=took_ms, refused=refused)

    async def settle(
        self,
        step_id: uuid.UUID,
        state: StepState,
        *,
        tokens_in: int = 0,
        tokens_out: int = 0,
        took_ms: float = 0.0,
        rows: int | None = None,
        values: dict[str, Level] | None = None,
        stand_ins: dict[str, int] | None = None,
        readable: dict[str, list[str]] | None = None,
        refused: Refused | None = None,
        unsent: bool = False,
    ) -> None:
        """Close a step: sent or failed, with its tokens, time and, for a query or a list, its rows; a sent step adds
        to the day's roll-up, and a sent file read to what the session holds. ``values``: the fields a query sent the
        LLM values of, at their level, with ``stand_ins`` the values sent as stand-ins; a Readable one the session
        holds from then on. ``readable``: the values themselves of those Readable fields, kept with the step's text
        and cleared with it. ``refused``: what refused a step that was open (a tool that refused its own call), written
        as its refusal and marked recorded. ``unsent``: the step failed before it was let through, so its text is
        emptied; empty says nothing left, where no text says it was cleared."""
        connection_id, fields = self._fields.pop(step_id, (None, {}))
        fields = fields | (values or {})
        reading = self._reading.pop(step_id, None)
        if reading is not None and state is StepState.SENT and rows is None:
            self.read.add(reading)
        if state is StepState.SENT:
            self.held |= {t for t, lv in (values or {}).items() if lv is Level.READABLE}
            for t, n in (stand_ins or {}).items():
                self.sent_stand_ins[t] = self.sent_stand_ins.get(t, 0) + n
            self._hold(readable or {})
        async with self.database.session() as session:
            await session.execute(
                update(RunStep)
                .where(RunStep.id == step_id)
                .values(
                    state=state,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    took_ms=took_ms,
                    rows=rows,
                    **(
                        {"refusal": refused.code, "refusal_detail": {"detail": refused.detail, **refused.extra}}
                        if refused
                        else {}
                    ),
                    **({"cap_policy_id": cap_id} if (cap_id := _refusing_cap(refused)) else {}),
                )
            )
            if refused is not None:
                refused.recorded = True
            if unsent:
                emptied = update(StepText).where(StepText.step_id == step_id)
                await session.execute(emptied.values(text=self.box.encrypt({"text": ""})))
            if values:
                sent = insert(StepField).values(self._field_rows(step_id, values, stand_ins or {}))
                await session.execute(
                    sent.on_conflict_do_update(
                        index_elements=["step_id", "day", "target"],
                        set_={"level": sent.excluded.level, "stand_ins": sent.excluded.stand_ins},
                    )
                )
                await self._save_stand_ins(session)
            if readable and self.session_id is not None:
                await self._keep_readable(session, step_id, readable)
            if state is StepState.SENT and fields:
                rows = [
                    {
                        "id": uuid.uuid7(),
                        "day": _today(),
                        "graph_id": self.graph.id if self.graph else None,
                        "agent_id": self.agent_id,
                        "connection_id": connection_id,
                        "private": self._private.get(connection_id) if connection_id else None,
                        "target": t,
                        "level": lv,
                        "steps": 1,
                    }
                    for t, lv in fields.items()
                ]
                stmt = insert(StepFieldDaily).values(rows)
                await session.execute(
                    stmt.on_conflict_do_update(
                        constraint="uq_step_fields_daily_key", set_={"steps": StepFieldDaily.steps + 1}
                    )
                )

    async def _keep_readable(self, session: AsyncSession, step_id: uuid.UUID, readable: dict[str, list[str]]) -> None:
        """Keep ``readable`` with the step's text, for the session's later runs; nothing when the text was cleared
        while the step ran."""
        row = await session.scalar(select(StepText).where(StepText.step_id == step_id).with_for_update())
        if row is not None:
            kept = self.box.decrypt(row.text)
            row.text = self.box.encrypt({**kept, "readable": json.dumps(readable, ensure_ascii=False)})


async def clear_texts(session: AsyncSession, session_ids: list[uuid.UUID]) -> None:
    """Clear what the steps of these conversations sent, for a conversation kept without its text; deleting a
    conversation clears it too. The steps themselves stay for Activity."""
    await session.execute(delete(StepText).where(StepText.session_id.in_(session_ids)))


def _partition(day: date) -> str:
    return f"step_fields_{day:%Y%m%d}"


async def ensure_partitions(session: AsyncSession, *, ahead: int = 7) -> int:
    """Make ``step_fields``' partitions for tomorrow and the ``ahead`` days after; the number made."""
    made = 0
    for n in range(1, ahead + 2):
        day = _today() + timedelta(days=n)
        exists = await session.scalar(text("SELECT to_regclass(:name)"), {"name": _partition(day)})
        if exists is None:
            await session.execute(
                text(
                    f'CREATE TABLE "{_partition(day)}" PARTITION OF step_fields '
                    f"FOR VALUES FROM ('{day.isoformat()}') TO ('{(day + timedelta(days=1)).isoformat()}')"
                )
            )
            made += 1
    return made


async def drop_old_partitions(session: AsyncSession, keep_days: int) -> int:
    """Drop the days of ``step_fields`` older than ``keep_days`` (-1 keeps every day); the number dropped."""
    if keep_days < 0:
        return 0
    cutoff = _today() - timedelta(days=keep_days)
    names = await session.scalars(
        text(
            "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
            "JOIN pg_class p ON p.oid = i.inhparent "
            "WHERE p.relname = 'step_fields' AND c.relname ~ '^step_fields_[0-9]{8}$'"
        )
    )
    dropped = 0
    for name in list(names):
        if datetime.strptime(name.removeprefix("step_fields_"), "%Y%m%d").date() < cutoff:
            await session.execute(text(f'DROP TABLE "{name}"'))
            dropped += 1
    await session.execute(delete(StepField).where(StepField.day < cutoff))  # what the default partition holds
    return dropped


def as_text(messages: list[dict[str, object]]) -> str:
    """Messages as one text, the way a step keeps what it sent."""
    return json.dumps(messages, ensure_ascii=False, default=str)
