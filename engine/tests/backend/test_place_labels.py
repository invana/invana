"""A stored place reads back for every section: one unreadable section breaks Home for the person on it.

Needs only PostgreSQL: a place is built unsaved, with no refs, so nothing else is read.
"""

# ruff: noqa: RUF001, RUF003 — labels are joined with ›, as Studio's breadcrumb is

import uuid
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from invana.backend.home.places import Area, Section, UserPlace, place_ref


def _label(client: TestClient, section: Section) -> str:
    async def run() -> str:
        place = UserPlace(
            user_id=uuid.uuid4(),
            graph_id=uuid.uuid4(),
            area=Area.MODEL,
            section=section,
            visited_at=datetime.now(UTC),
        )
        async with client.app.state.database.session() as session:
            return (await place_ref(session, place)).label

    return client.portal.call(run)


def test_a_place_on_a_health_page_reads_back_with_its_label(client: TestClient) -> None:
    assert _label(client, Section.PERFORMANCE) == "Model › Performance"
    assert _label(client, Section.USAGE) == "Model › Usage"


def test_every_section_reads_back_without_its_refs(client: TestClient) -> None:
    for section in Section:
        assert _label(client, section), section
