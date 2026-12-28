"""The type icon set is pinned here, in the order a person sees it, and the engine's constant is held to it.

Changing the set means changing this pin and canvas's (``scripts/type-icon-names.mjs``).
"""

from invana.backend.ontology.icons import TYPE_ICONS

PINNED = (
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


def test_the_engine_set_is_the_pinned_set() -> None:
    assert len(PINNED) == len(set(PINNED)) == 41
    assert "hexagon" not in PINNED  # what a type with no icon draws
    assert frozenset(PINNED) == TYPE_ICONS
