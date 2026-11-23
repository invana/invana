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
released: 2026-11-18
icon: icon.svg
capabilities: [check]
connector: {package}.connector:Missing
{extra}"""
QUICK_LINKS = "links:\n  quick:\n" + "    - {title: Page, url: https://example.com/}\n" * 5


def _package(root: Path, package: str, kind: str, icon: bytes, extra: str = "") -> None:
    folder = root / package
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "manifest.yaml").write_text(MANIFEST.format(kind=kind, package=package, extra=extra))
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
    ("package", "kind", "icon", "extra", "reason"),
    [
        ("example_kind", "other", b"<svg/>", "", "entry point is 'example'"),
        ("example_icon", "example", b"x" * (MAX_ICON_BYTES + 1), "", "the most is"),
        ("example_links", "example", b"<svg/>", QUICK_LINKS, "at most 4 items"),
    ],
)
def test_a_bad_manifest_is_refused(
    package: str, kind: str, icon: bytes, extra: str, reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package(tmp_path, package, kind, icon, extra)
    monkeypatch.syspath_prepend(tmp_path)
    entry_point = EntryPoint("example", package, "invana.connectors")

    with pytest.raises(ValueError, match=reason):
        read_manifest(entry_point)

    registry = Registry("invana.connectors", "connector kind", read_manifest)
    monkeypatch.setattr("invana.backend.core.registry.entry_points", lambda group: [entry_point])
    assert registry.items() == {}  # left out and logged, not raised


def test_a_package_that_failed_to_load_is_picked_up_once_it_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reload can catch a package mid-edit; the registry must not keep it out for the process's life."""
    _package(tmp_path, "example_later", "other", b"<svg/>")  # its kind is not its entry point's name
    monkeypatch.syspath_prepend(tmp_path)
    entry_point = EntryPoint("example", "example_later", "invana.connectors")
    registry = Registry("invana.connectors", "connector kind", read_manifest)
    monkeypatch.setattr("invana.backend.core.registry.entry_points", lambda group: [entry_point])

    assert registry.items() == {}
    manifest = tmp_path / "example_later" / "manifest.yaml"
    manifest.write_text(MANIFEST.format(kind="example", package="example_later", extra=""))  # fixed on disk
    assert list(registry.items()) == ["example"]
