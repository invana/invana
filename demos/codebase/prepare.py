#!/usr/bin/env python3
"""Read the workspaces of a codebase and write them as the files ``invana loads create`` reads.

Source: the ``package.json`` of every app and package in each workspace, and the workspace's own
``pnpm-workspace.yaml``. Nothing is fetched and nothing is committed: this writes
``data/<Type>.csv`` for each type of the model in ``model/codebase.linkml.yaml``, nodes before
edges, named so a folder load finds them.

What it keeps and what it changes:

- a package of the workspaces is a ``package`` node and a dependency on one is a ``depends_on`` edge;
  a name no workspace holds is an ``external`` node and a ``uses`` edge: the packages' own declared
  dependencies only, never what those pull in;
- a workspace's members come from the globs of its ``pnpm-workspace.yaml`` or the ``workspaces`` key
  of its root ``package.json``; the root itself is not a member;
- an override or a declared ``link:`` / ``file:`` path makes the edge ``link``; ``workspace:`` makes
  it ``workspace``; anything else is ``published``;
- one edge per dependent and dependency, the way a loader keys an edge: when a package names another
  in more than one scope, the first of ``dependencies``, ``peerDependencies``, ``devDependencies`` wins.

Standard library only, so any Python 3.10 or later runs it. Safe to re-run: ``data/`` is replaced
only when every file was written.

    python3 demos/codebase/prepare.py [--workspace NAME=PATH ...] [--out demos/codebase/data]

Without ``--workspace`` it reads the Studio workspace of this repository and, beside this repository,
any ``design-kit`` and ``canvas`` checkout. Each ``--workspace`` adds one.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from pathlib import Path

SCOPES = ("dependencies", "peerDependencies", "devDependencies")  # the one an edge keeps, first wins
COLUMNS = {
    "workspace": ["name", "package_manager"],
    "package": ["name", "kind", "version", "path", "private", "workspace"],
    "in_workspace": ["from", "to"],
    "external": ["name", "ecosystem"],
    "depends_on": ["from", "to", "scope", "range", "link_kind"],
    "uses": ["from", "to", "scope", "range"],
}
LOCKFILES = {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "package-lock.json": "npm"}


def read_json(path: Path) -> dict:
    """The JSON object in ``path``, or stop naming the file."""
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        sys.exit(f"Cannot read {path}: {error}")
    if not isinstance(body, dict):
        sys.exit(f"{path} is not a JSON object.")
    return body


def yaml_block(text: str, key: str) -> list[str]:
    """The indented lines under a top-level ``key:`` of a YAML file, comments and blanks dropped."""
    lines, inside = [], False
    for line in text.splitlines():
        if re.match(rf"^{key}:\s*$", line):
            inside = True
        elif inside and line and not line[0].isspace() and not line.startswith("#"):
            break
        elif inside and line.strip() and not line.strip().startswith("#"):
            lines.append(line.strip())
    return lines


def unquote(text: str) -> str:
    return text.strip().strip("\"'")


def member_globs(root: Path) -> list[str]:
    """The folder globs that name the members of the workspace at ``root``."""
    pnpm = root / "pnpm-workspace.yaml"
    if pnpm.exists():
        return [
            unquote(line[1:])
            for line in yaml_block(pnpm.read_text(encoding="utf-8"), "packages")
            if line.startswith("-")
        ]
    declared = read_json(root / "package.json").get("workspaces", [])
    return declared.get("packages", []) if isinstance(declared, dict) else declared


def overrides(root: Path) -> dict[str, str]:
    """The ``name -> link:/file:/workspace: path`` overrides the workspace declares."""
    found: dict[str, str] = {}
    pnpm = root / "pnpm-workspace.yaml"
    if pnpm.exists():
        for line in yaml_block(pnpm.read_text(encoding="utf-8"), "overrides"):
            name, _, value = line.partition(": ")
            found[unquote(name)] = unquote(value)
    found.update(read_json(root / "package.json").get("pnpm", {}).get("overrides", {}))
    return {n: v for n, v in found.items() if v.startswith(("link:", "file:", "workspace:"))}


def link_kind(value: str) -> str:
    if value.startswith("workspace:"):
        return "workspace"
    return "link" if value.startswith(("link:", "file:")) else "published"


def members(name: str, root: Path) -> list[dict]:
    """Every app and package of the workspace: its ``package.json`` and where it sits."""
    if not (root / "package.json").exists():
        sys.exit(f"{name}: no package.json in {root}")
    manager = next((m for f, m in LOCKFILES.items() if (root / f).exists()), "")
    out = []
    for pattern in member_globs(root):
        if pattern.startswith("!"):
            continue
        for folder in sorted(root.glob(pattern)):
            if (folder / "package.json").exists() and folder != root:
                out.append(
                    {
                        "workspace": name,
                        "manager": manager,
                        "root": root,
                        "folder": folder,
                        "json": read_json(folder / "package.json"),
                    }
                )
    return out


def build(workspaces: dict[str, Path]) -> dict[str, list[dict[str, str]]]:
    """The rows of every type."""
    found = [m for name, root in workspaces.items() for m in members(name, root)]
    names: dict[str, dict] = {}
    for m in found:
        name = m["json"].get("name")
        if not name:
            sys.exit(f"{m['folder']} has no package name.")
        if name in names:
            sys.exit(f"The package {name!r} is in two places; the load would merge them.")
        names[name] = m
    packages, edges, uses, third_party = [], [], [], set()
    for name, m in names.items():
        rel = m["folder"].relative_to(m["root"])
        packages.append(
            {
                "name": name,
                "kind": "app" if rel.parts[0] == "apps" else "package",
                "version": m["json"].get("version", ""),
                "path": rel.as_posix(),
                "private": str(bool(m["json"].get("private"))).lower(),
                "workspace": m["workspace"],
            }
        )
        pinned = overrides(m["root"])
        kept: dict[str, dict[str, str]] = {}
        used: dict[str, dict[str, str]] = {}
        for scope in SCOPES:
            for target, declared in sorted(m["json"].get(scope, {}).items()):
                if target in names:
                    value = pinned.get(target, declared)
                    kept.setdefault(
                        target,
                        {"from": name, "to": target, "scope": scope, "range": value, "link_kind": link_kind(value)},
                    )
                else:
                    third_party.add(target)
                    used.setdefault(target, {"from": name, "to": target, "scope": scope, "range": declared})
        edges.extend(kept[t] for t in sorted(kept))
        uses.extend(used[t] for t in sorted(used))
    return {
        "workspace": [
            {"name": n, "package_manager": next(m["manager"] for m in found if m["workspace"] == n)}
            for n in workspaces
            if any(m["workspace"] == n for m in found)
        ],
        "package": packages,
        "in_workspace": [{"from": p["name"], "to": p["workspace"]} for p in packages],
        "external": [{"name": n, "ecosystem": "npm"} for n in sorted(third_party)],
        "depends_on": edges,
        "uses": uses,
    }


def write(path: Path, columns: list[str], records: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def default_workspaces(here: Path) -> dict[str, Path]:
    """The Studio workspace of this repository, and any design-kit or canvas checkout beside it."""
    repo = here.parent.parent
    found = {"studio": repo / "studio"}
    for sibling in ("design-kit", "canvas"):
        if (repo.parent / sibling / "package.json").exists():
            found[sibling] = repo.parent / sibling
    return found


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--workspace", action="append", default=[], metavar="NAME=PATH", help="Add a workspace to read."
    )
    parser.add_argument(
        "--out", type=Path, default=here / "data", help="Where to write (default: data/ beside this file)."
    )
    args = parser.parse_args()
    workspaces = default_workspaces(here)
    for item in args.workspace:
        name, _, path = item.partition("=")
        if not name or not path:
            sys.exit(f"--workspace wants NAME=PATH, got {item!r}")
        workspaces[name] = Path(path).expanduser().resolve()
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = out.parent / f".{out.name}.staging"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    rows = build(workspaces)
    for name, records in rows.items():
        write(staging / f"{name}.csv", COLUMNS[name], records)
    out.mkdir(parents=True, exist_ok=True)
    for item in staging.iterdir():
        item.replace(out / item.name)
    staging.rmdir()
    for name, records in rows.items():
        print(f"{name:20} {len(records):>7,}")
    print(f"{'total':20} {sum(map(len, rows.values())):>7,}   written to {out}")


if __name__ == "__main__":
    main()
