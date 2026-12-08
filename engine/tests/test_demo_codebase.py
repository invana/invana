"""``demos/codebase/prepare.py`` turns workspaces into nodes and edges; run on real folders, no mocks."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "demos" / "codebase" / "prepare.py"
spec = importlib.util.spec_from_file_location("codebase_prepare", SCRIPT)
prepare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)


def package(root: Path, folder: str, body: dict) -> None:
    (root / folder).mkdir(parents=True)
    (root / folder / "package.json").write_text(json.dumps(body))


def workspace(root: Path) -> Path:
    root.mkdir()
    (root / "package.json").write_text('{"name": "root"}')
    (root / "pnpm-workspace.yaml").write_text(
        'packages:\n  - "apps/*"\n  - "packages/*"\noverrides:\n  "@x/ui": link:../ui\n'
    )
    package(
        root, "apps/web", {"name": "web", "dependencies": {"@x/ui": "1.0.0", "@x/kit": "workspace:*", "react": "19"}}
    )
    package(root, "packages/kit", {"name": "@x/kit", "devDependencies": {"@x/ui": "1.0.0"}})
    package(root, "packages/ui", {"name": "@x/ui", "version": "1.0.0"})
    return root


def test_packages_and_dependencies_become_nodes_and_typed_edges(tmp_path: Path) -> None:
    rows = prepare.build({"w": workspace(tmp_path / "w")})
    assert {(p["name"], p["kind"]) for p in rows["package"]} == {
        ("web", "app"),
        ("@x/kit", "package"),
        ("@x/ui", "package"),
    }
    edges = {(e["from"], e["to"], e["scope"]): e["link_kind"] for e in rows["depends_on"]}
    assert edges == {
        ("web", "@x/ui", "dependencies"): "link",
        ("web", "@x/kit", "dependencies"): "workspace",
        ("@x/kit", "@x/ui", "devDependencies"): "link",
    }
    assert {e["name"] for e in rows["external"]} == {"react"}
    assert [(u["from"], u["to"]) for u in rows["uses"]] == [("web", "react")]


def test_a_name_no_workspace_holds_is_external_never_a_depends_on_edge_and_a_repeated_package_stops_the_run(
    tmp_path: Path,
) -> None:
    rows = prepare.build({"w": workspace(tmp_path / "w")})
    assert all(e["to"] != "react" for e in rows["depends_on"])
    other = workspace(tmp_path / "v")
    with pytest.raises(SystemExit):
        prepare.build({"w": tmp_path / "w", "v": other})
