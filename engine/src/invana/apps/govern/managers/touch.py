"""Recording and reading what a run engaged.

The interpreter writes one of these per engagement, beside the ledger entry it
projects. Nothing here computes a percentage or a score: the readings are
*allowed*, *touched*, *never touched* and *refused*, and what to do about the
difference is a person's call, not one made for them.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.govern.addressing import parse_address
from invana.apps.govern.models import RunTouch, TouchDirection
from invana.apps.govern.querysets import TouchQuerySet
from invana.apps.govern.rules import Verdict
from invana.core.errors import NotFoundError


class TouchManager:
    touches_qs = TouchQuerySet()

    async def record(
        self,
        session: AsyncSession,
        *,
        run_id: str,
        graph_id: str,
        seq: int,
        address: str,
        direction: TouchDirection | str,
        step_key: str | None = None,
        verdict: Verdict | None = None,
        volume: dict | None = None,
        applied: dict | None = None,
        sent: dict | None = None,
        query: dict | None = None,
        cost_usd: float | None = None,
        duration_ms: int | None = None,
    ) -> RunTouch:
        """One engagement, projected from one ledger entry.

        ``seq`` is the ``task_stream`` sequence this row derives from — carried
        rather than generated, which is what keeps the table rebuildable from
        the ledger and the ledger authoritative when the two disagree
        ([GV20](docs/for-developers/modules/govern/spec.md)).
        """
        parsed = parse_address(address)
        touch = RunTouch(
            run_id=run_id,
            graph_id=graph_id,
            seq=seq,
            step_key=step_key,
            address=address,
            layer=parsed.layer.value,
            sublayer=parsed.sublayer,
            participant=parsed.name,
            direction=TouchDirection(direction).value,
            rule_matched=verdict.rule_matched if verdict else None,
            why=verdict.why if verdict else None,
            volume=volume or {},
            applied=applied or {},
            sent=sent or {},
            query=query or {},
            cost_usd=cost_usd,
            duration_ms=duration_ms,
        )
        return await self.touches_qs.add(session, touch)

    async def for_run(self, session: AsyncSession, *, run_id: str) -> list[RunTouch]:
        return await self.touches_qs.list_for_run(session, run_id)

    async def at(self, session: AsyncSession, *, run_id: str, seq: int) -> RunTouch:
        touch = await self.touches_qs.get_at(session, run_id, seq)
        if touch is None:
            raise NotFoundError("No touch was recorded at that point in this run.")
        return touch

    async def counts(self, session: AsyncSession, *, run_id: str) -> dict[str, int]:
        return await self.touches_qs.counts_for_run(session, run_id)

    async def readings(self, session: AsyncSession, *, run_id: str, allowed: list[str]) -> dict[str, list[str]]:
        """*allowed · touched · never touched · refused* — the retune's evidence.

        **Declared is half of it.** The lens says what may participate; this
        says what did. Three allowed and never touched reads *narrow?*; two
        refused reads *widen, or accept cannot answer deliberately*.
        """
        touched = await self.touches_qs.distinct_addresses(session, run_id)
        refused = [touch.address for touch in await self.touches_qs.list_for_run(session, run_id) if touch.was_refused]
        touched_set, refused_set = set(touched), dict.fromkeys(refused)
        return {
            "allowed": sorted(allowed),
            "touched": sorted(touched_set),
            "never_touched": sorted(set(allowed) - touched_set),
            "refused": list(refused_set),
        }

    async def compare(self, session: AsyncSession, *, run_a: str, run_b: str) -> dict[str, list[str]]:
        """What B touched that A did not — **the diff is the deliverable**.

        Two runs that each happened for real, placed side by side. Nothing is
        simulated and no answer is synthesised from another
        ([WO4](docs/for-developers/modules/govern/features/worlds.md)).
        """
        by_run = await self.touches_qs.addresses_for_runs(session, [run_a, run_b])
        a, b = by_run.get(run_a, set()), by_run.get(run_b, set())
        return {
            "only_in_a": sorted(a - b),
            "only_in_b": sorted(b - a),
            "shared": sorted(a & b),
        }
