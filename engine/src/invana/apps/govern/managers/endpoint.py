"""Which model answers, and whether a model may stop being offered.

Two rules that both need a lens and a provider in the same room, so they live
in Govern — the band that may read both.

**Resolution** ([PM14](docs/for-developers/modules/agents/features/providers-and-models.md)).
With ``is_default`` and ``agents.llm_config_id`` both gone, a run picks its
model exactly one way: compose the effective lens, resolve the role against it,
and look the address up in ``llm_models``. Where the lens casts nothing, the
**shipped cast** over the Graph's own models answers; where the Graph offers no
models at all, it is the 422 that routes a person to ``Agents → LLMs``.

**Removal** ([PM11](docs/for-developers/modules/agents/features/providers-and-models.md)).
A model a cast names cannot quietly stop existing — the refusal names the
worlds, and the recourse is to retune them first. A model nothing names says so,
so the safe case is visibly safe.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.govern.cast import resolve as resolve_role
from invana.apps.govern.cast import shipped_cast
from invana.apps.govern.catalogue import Catalogue
from invana.apps.govern.models import Lens
from invana.apps.govern.querysets import LensQuerySet
from invana.apps.govern.rules import Effective, Role
from invana.apps.llm_providers.endpoint import LLMEndpoint, split_address
from invana.apps.llm_providers.managers import LLMProviderManager
from invana.apps.llm_providers.models import LLMModel, LLMProvider
from invana.apps.llm_providers.querysets import LLMModelQuerySet
from invana.core.errors import ConflictError, ValidationError


class NoEndpointError(ValidationError):
    """The Graph offers no model this run could call. A 422 that routes a person
    to ``Agents → LLMs`` rather than a failure three steps in."""


class LLMEndpointManager:
    models = LLMModelQuerySet()
    lenses = LensQuerySet()
    providers = LLMProviderManager()
    catalogue = Catalogue()

    async def resolve(
        self,
        session: AsyncSession,
        *,
        graph_id: str,
        effective: Effective | None = None,
        role: Role | str = Role.decide,
        prefer_model_row_id: str | None = None,
    ) -> LLMEndpoint:
        """The endpoint this run calls, or a 422 naming what is missing.

        ``prefer_model_row_id`` is an explicit pick — a person naming the model
        for this one ask. It still has to be a model this Graph offers; it does
        **not** bypass the cast's check, because a pick is a resolution and not a
        widening ([GV6](docs/for-developers/modules/govern/spec.md)).
        """
        offered = await self.models.endpoints_for_graph(session, graph_id)
        if not offered:
            raise NoEndpointError("No LLM is configured for this graph — add a provider in Agents → LLMs.")

        if prefer_model_row_id:
            picked = next((e for e in offered if e.model.id == prefer_model_row_id), None)
            if picked is None:
                raise ValidationError("That model was not found for this graph.")
            return picked

        address = self._cast_address(offered, effective=effective, role=role)
        if address is None:
            raise NoEndpointError(
                f"Nothing casts {Role(role).value} and no model this graph offers can stand in for it."
            )

        segments = split_address(address)
        found = next((e for e in offered if (e.row.name, e.model.model_id) == segments), None) if segments else None
        if found is None:
            # The cast names a model this Graph does not offer — a real
            # misconfiguration, and the refusal says which address, because
            # that is the string somebody has to go and fix.
            raise NoEndpointError(f"{address} is cast for {Role(role).value}, and this graph does not offer it.")
        return found

    def _cast_address(
        self,
        offered: list[LLMEndpoint],
        *,
        effective: Effective | None,
        role: Role | str,
    ) -> str | None:
        """The address for a role — the lens's, else the shipped cast's.

        The shipped cast is computed over what the Graph *offers*, so a Graph
        with providers and no cast still runs
        ([PM4](docs/for-developers/modules/agents/features/providers-and-models.md)).
        """
        shipped = shipped_cast([(e.address, e.capabilities) for e in offered])
        if effective is None:
            return shipped.get(Role(role).value)
        resolution = resolve_role(effective, role=role, shipped=shipped)
        if not resolution.allowed or resolution.address is None:
            # A denied cast is the lens refusing this run, and it already carries
            # the sentence that names its bound.
            raise ValidationError(resolution.refusal or "This run cannot open.")
        return resolution.address

    # ── removal, and the worlds that stand in its way ────────────────────────

    async def remove_model(
        self,
        session: AsyncSession,
        *,
        provider: LLMProvider,
        model: LLMModel,
        actor_id: str,
    ) -> None:
        address = LLMEndpoint(row=provider, model=model).address
        named_by = await self.worlds_naming(session, graph_id=provider.graph_id, address=address)
        if named_by:
            raise ConflictError(
                f"{address} is cast by {', '.join(named_by)}. "
                "Retune those worlds first — removing it would change what produces their answers."
            )
        await self.providers.remove_model(session, provider=provider, model=model, actor_id=actor_id)

    async def worlds_naming(self, session: AsyncSession, *, graph_id: str, address: str) -> list[str]:
        """The lenses whose ``cast`` resolves any role to this address.

        Named lenses only — worlds and guardrails. An unnamed lens belongs to
        one past run and is private to it, so naming it in a refusal would give
        a person nothing they could go and retune
        ([WO1](docs/for-developers/modules/govern/features/worlds.md)).

        Reads the lenses rather than a counter: a counter can disagree with the
        rows it counts ([data model § 8](docs/for-developers/building-engine/govern-and-agents-data-model.md)).
        """
        out: list[str] = []
        for lens in await self.lenses.list_for_graph(session, graph_id):
            if address in (lens.cast or {}).values():
                out.append(self._name_of(lens))
        return out

    @staticmethod
    def _name_of(lens: Lens) -> str:
        return lens.display_name
