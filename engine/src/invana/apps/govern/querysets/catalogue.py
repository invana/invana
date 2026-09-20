"""The reads the participant catalogue is built from.

Everything here is a query against a table another app owns — published model
versions, their property keys, the stitches between them, the configured
providers. Govern reads them and stores nothing: what a Graph may address is a
view over what it already declares
([GV21](docs/for-developers/modules/govern/spec.md)).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.apps.llm_providers.models import LLMProvider
from invana.apps.modeller.models import (
    GraphModel,
    GraphVersion,
    ModelLink,
    PropertyKeyDefinition,
)


class CatalogueQuerySet:
    async def published_versions(
        self, session: AsyncSession, graph_id: str
    ) -> list[tuple[str, str | None, dict[str, Any], list[str]]]:
        """``(model name, version label, axes, property names)`` per active version.

        Only ``active`` versions: a draft is not something a run can be pointed
        at, so offering one in a world's picker would be offering a narrowing
        that cannot be enforced.
        """
        stmt = (
            select(GraphVersion.id, GraphModel.name, GraphVersion.version, GraphVersion.axes)
            .join(GraphModel, GraphModel.id == GraphVersion.model_id)
            .where(GraphModel.graph_id == graph_id, GraphVersion.status == "active")
            .order_by(GraphModel.name, GraphVersion.created_at)
        )
        rows = (await session.execute(stmt)).all()
        if not rows:
            return []

        keys = (
            await session.execute(
                select(PropertyKeyDefinition.version_id, PropertyKeyDefinition.name)
                .where(PropertyKeyDefinition.version_id.in_([row[0] for row in rows]))
                .order_by(PropertyKeyDefinition.name)
            )
        ).all()
        by_version: dict[str, list[str]] = {}
        for version_id, name in keys:
            by_version.setdefault(version_id, []).append(name)

        return [
            (model_name, version_label, axes or {}, by_version.get(version_id, []))
            for version_id, model_name, version_label, axes in rows
        ]

    async def version_label(self, session: AsyncSession, version_id: str) -> tuple[str, str | None] | None:
        """``(model name, version label)`` for one version — the address's two parts.

        A separate read because ``GraphVersion.schema`` is lazy and a run holds
        the version, not the model: touching the relationship in an async
        session is a ``MissingGreenlet``, and an address that cannot be built is
        a participant that cannot be governed.
        """
        stmt = (
            select(GraphModel.name, GraphVersion.version)
            .join(GraphModel, GraphModel.id == GraphVersion.model_id)
            .where(GraphVersion.id == version_id)
        )
        row = (await session.execute(stmt)).first()
        return (row[0], row[1]) if row else None

    async def stitch_names(self, session: AsyncSession, graph_id: str) -> list[str]:
        """The declared links, addressed ``graph_data/stitch/<source>_<target>``,
        with ``@<edge_type>`` on a relationship
        ([GV24](docs/for-developers/modules/govern/spec.md)).

        The edge type is part of the address because it is part of the identity:
        ``uq_model_link`` keys a stitch on its endpoints **and** ``edge_type``, so
        ``Tweet -[LINKS_TO]-> Article`` and ``Tweet -[ABOUT]-> Article`` are two
        participants. Without it they collapse onto one string, the catalogue
        returns it twice, and no rule can reach one without reaching the other.

        An anchor carries no edge type and keeps the bare pair. A stitch is
        permitted or denied whole either way — *no links* is a real narrowing,
        and it is what `Nothing leaves` and half the worlds in the design say.
        """
        stmt = (
            select(ModelLink.source_type, ModelLink.target_type, ModelLink.edge_type)
            .where(ModelLink.graph_id == graph_id, ModelLink.status == "active")
            .order_by(ModelLink.source_type, ModelLink.target_type, ModelLink.edge_type)
        )
        rows = (await session.execute(stmt)).all()
        return [
            f"{source}_{target}@{edge_type}".lower() if edge_type else f"{source}_{target}".lower()
            for source, target, edge_type in rows
        ]

    async def provider_models(self, session: AsyncSession, graph_id: str) -> list[tuple[str, str]]:
        """``(provider row name, model id)`` — the two segments after ``llm/``."""
        return [(name, model_id) for _, name, model_id in await self.provider_rows(session, graph_id)]

    async def provider_rows(self, session: AsyncSession, graph_id: str) -> list[tuple[str, str, str]]:
        """``(provider id, provider row name, model id)`` for every configured row.

        The id rides along because a run holds an ``LLMProvider`` row and has to
        reach the **address** of it: naming the participant is what lets the
        lens decide and the touch record it ([GV4](docs/for-developers/modules/govern/spec.md)).
        The naming is done in one place so the address a rule was written against
        and the address a run is checked at are the same string.

        **Interim.** Until ``llm_providers`` splits into a row plus its models,
        one row *is* one model and it carries no name of its own, so the row's
        name is derived from its kind and disambiguated by id where a Graph has
        two of the same vendor. The address shape is already the final one, so
        the rules written against it survive the split — which is the property
        that matters, and the reason to derive rather than wait.
        """
        stmt = (
            select(LLMProvider.id, LLMProvider.provider, LLMProvider.model_id)
            .where(LLMProvider.graph_id == graph_id)
            .order_by(LLMProvider.created_at)
        )
        rows = (await session.execute(stmt)).all()

        seen: dict[str, int] = {}
        for _, provider, _model in rows:
            kind = provider.value if hasattr(provider, "value") else str(provider)
            seen[kind] = seen.get(kind, 0) + 1

        out: list[tuple[str, str, str]] = []
        for provider_id, provider, model_id in rows:
            kind = provider.value if hasattr(provider, "value") else str(provider)
            name = kind if seen[kind] == 1 else f"{kind}-{provider_id[:8]}"
            out.append((provider_id, name, model_id))
        return out
