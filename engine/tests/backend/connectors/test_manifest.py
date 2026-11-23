"""A connector package's manifest is read without importing its connector, and a bad one is refused."""

from importlib.metadata import EntryPoint
from pathlib import Path

import pytest

from invana.backend.connectors.manifest import MAX_ICON_BYTES, read_manifest
from invana.backend.core.registry import Registry

MANIFEST = """\
manifest: 1
kind: {kind}
title: Example
summary: An example graph database.
category: graph-database
protocol: cypher
publisher: Invana
icon: icon.svg
capabilities: [check]
connector: {package}.connector:Missing
"""


def _package(root: Path, package: str, kind: str, icon: bytes) -> None:
    folder = root / package
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "manifest.yaml").write_text(MANIFEST.format(kind=kind, package=package))
    (folder / "icon.svg").write_bytes(icon)


def test_a_manifest_is_read_without_importing_the_connector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _package(tmp_path, "example_ok", "example", b"<svg/>")
    monkeypatch.syspath_prepend(tmp_path)

    installed = read_manifest(EntryPoint("example", "example_ok", "invana.connectors"))

    assert installed.manifest.title == "Example"
    assert installed.icon == "data:image/svg+xml;base64,PHN2Zy8+"
    with pytest.raises(ModuleNotFoundError):  # the connector module is only imported when asked for
        installed.connector()


@pytest.mark.parametrize(
    ("package", "kind", "icon", "reason"),
    [
        ("example_kind", "other", b"<svg/>", "entry point is 'example'"),
        ("example_icon", "example", b"x" * (MAX_ICON_BYTES + 1), "the most is"),
    ],
)
def test_a_bad_manifest_is_refused(
    package: str, kind: str, icon: bytes, reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package(tmp_path, package, kind, icon)
    monkeypatch.syspath_prepend(tmp_path)
    entry_point = EntryPoint("example", package, "invana.connectors")

    with pytest.raises(ValueError, match=reason):
        read_manifest(entry_point)

    registry = Registry("invana.connectors", "connector kind", read_manifest)
    monkeypatch.setattr("invana.backend.core.registry.entry_points", lambda group: [entry_point])
    assert registry.items() == {}  # left out and logged, not raised
