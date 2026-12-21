"""The type icon set is the product spec's: the **Set** row of `ontology_type_icons` in `model/spec.md`.

The spec lives in the product-docs repo, which CI does not check out, so the set is pinned here in the spec's
order and the engine's constant is held to it. When a product-docs checkout sits beside this repo (or
``INVANA_PRODUCT_DOCS`` names one), the pin is also held to the spec itself. Changing the set means changing the
spec, this pin and canvas's (``scripts/type-icon-names.mjs``).
"""

import os
import re
from pathlib import Path

import pytest

from invana.backend.ontology.icons import TYPE_ICONS

SPEC_SET = (
    "plane",
    "route",
    "map-pin",
    "globe",
    "flag",
    "building",
    "building-2",
    "landmark",
    "house",
    "store",
    "factory",
    "warehouse",
    "user",
    "users",
    "briefcase",
    "newspaper",
    "megaphone",
    "message-square",
    "mail",
    "phone",
    "hash",
    "tag",
    "file-text",
    "book",
    "calendar",
    "handshake",
    "badge-dollar-sign",
    "wallet",
    "credit-card",
    "shopping-cart",
    "package",
    "truck",
    "ship",
    "database",
    "server",
    "network",
    "shield",
    "heart-pulse",
    "graduation-cap",
    "cpu",
    "key",
)

REPO = Path(__file__).resolve().parents[4]  # the invana checkout
SPEC = Path("specs/products/model/spec.md")


def _spec_sets() -> list[tuple[Path, tuple[str, ...]]]:
    """Each product-docs checkout's Set row: from ``INVANA_PRODUCT_DOCS``, else the checkouts beside this repo."""
    named = os.environ.get("INVANA_PRODUCT_DOCS")
    roots = [Path(named)] if named else sorted(REPO.parent.glob("invana-product-docs*"))
    found = []
    for root in roots:
        spec = root / SPEC
        row = re.search(r"^\| Set \| (.*?) — ", spec.read_text(), re.M) if spec.is_file() else None
        if row:  # a branch from before the type icons has no Set row
            found.append((spec, tuple(re.findall(r"`([a-z0-9-]+)`", row.group(1)))))
    return found


def test_the_engine_set_is_the_pinned_spec_set() -> None:
    assert len(SPEC_SET) == len(set(SPEC_SET)) == 41
    assert "hexagon" not in SPEC_SET  # what a type with no icon draws
    assert frozenset(SPEC_SET) == TYPE_ICONS


def test_the_pin_is_the_spec_when_a_product_docs_checkout_is_beside_the_repo() -> None:
    sets = _spec_sets()
    if not sets:
        pytest.skip("no product-docs checkout with the type icon set beside this repo")
    for spec, names in sets:
        assert names == SPEC_SET, f"{spec} lists a different set"
