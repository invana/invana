#!/usr/bin/env python3
"""Fetch the air-routes dataset and write it as the files ``invana loads create`` reads.

Source: Kelvin R. Lawrence's air-routes graph, https://github.com/krlawrence/graph (Apache-2.0),
pinned to one commit and checked against a sha256, so the counts in the README stay true.
Nothing is committed from it: this writes ``data/<Type>.csv`` for each type of the model in
``model/air-routes.linkml.yaml``, nodes before edges, named so a folder load finds them.

What it changes, and why the upstream CSVs cannot be loaded as they are:

- one nodes file holds four types, told apart by ``~label``: split into one file each;
- edges name their ends by internal ``~id``, a loader wants the end's key (``code``): translated;
- one edges file holds two types: split by ``~label``, and ``contains`` by the kind of its source,
  because an edge type has one source type (``continent_contains``, ``country_contains``).

Standard library only, so any Python 3.10 or later runs it. Safe to re-run: a download whose
sha256 already matches is kept, and ``data/`` is replaced only when every file was written.

    python3 demos/air-routes/prepare.py [--out demos/air-routes/data]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

COMMIT = "7caa9216038e3240329c5b88bc1e5a73c93e1440"
BASE = f"https://raw.githubusercontent.com/krlawrence/graph/{COMMIT}/sample-data/"
FILES = {
    "air-routes-latest-nodes.csv": "4e5b51fe9d51902d74cfbcdf2382cd44eb41e992757d7d00c00731082ed1606f",
    "air-routes-latest-edges.csv": "01749b2717ccca5efe11c4b1f5e25f8c59ab682014104f3fb8bdb67e23b101b5",
}
NODE_COLUMNS = {  # node type -> upstream column (after "name:type" is cut to "name"), in output order
    "airport": [
        "code",
        "icao",
        "desc",
        "region",
        "runways",
        "longest",
        "elev",
        "country",
        "city",
        "lat",
        "lon",
        "type",
    ],
    "country": ["code", "desc", "type"],
    "continent": ["code", "desc", "type"],
    "version": ["code", "desc", "author", "date", "type"],
}
EDGE_COLUMNS = {"route": ["dist"], "continent_contains": [], "country_contains": []}


def fetch(name: str, raw: Path) -> Path:
    """The file ``name`` in ``raw``, downloaded when absent or wrong, and checked against its sha256."""
    path = raw / name
    if path.exists() and sha256(path) == FILES[name]:
        return path
    request = urllib.request.Request(
        BASE + name, headers={"User-Agent": "invana-demo-prepare"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        path.write_bytes(response.read())
    if sha256(path) != FILES[name]:
        path.unlink()
        sys.exit(
            f"{name} does not match its pinned sha256; the upstream file at {COMMIT[:9]} changed."
        )
    return path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows(path: Path) -> list[dict[str, str]]:
    """The CSV's rows, with ``name:type`` headers cut to ``name``."""
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        reader.fieldnames = [f.split(":")[0] for f in reader.fieldnames or []]
        return list(reader)


def write(path: Path, columns: list[str], records: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def build(nodes_csv: Path, edges_csv: Path, out: Path) -> dict[str, int]:
    """Write every type's file into ``out``; the number of records in each."""
    nodes = rows(nodes_csv)
    key_of: dict[str, str] = {}  # upstream ~id -> the node's code
    kind_of: dict[str, str] = {}  # upstream ~id -> the node's label
    counts: dict[str, int] = {}
    for label, columns in NODE_COLUMNS.items():
        mine = [n for n in nodes if n["~label"] == label]
        codes = [n["code"] for n in mine]
        if len(codes) != len(set(codes)):
            sys.exit(f"{label} has a repeated code; the load would merge two records.")
        for n in mine:
            key_of[n["~id"]], kind_of[n["~id"]] = n["code"], label
        write(out / f"{label}.csv", columns, mine)
        counts[label] = len(mine)
    edges = rows(edges_csv)
    split: dict[str, list[dict[str, str]]] = {name: [] for name in EDGE_COLUMNS}
    for e in edges:
        if e["~label"] == "route":
            name = "route"
        elif e["~label"] == "contains":
            name = f"{kind_of[e['~from']]}_contains"
        else:
            sys.exit(f"An edge labelled {e['~label']!r} is not in the model.")
        split[name].append({"from": key_of[e["~from"]], "to": key_of[e["~to"]], **e})
    for name, columns in EDGE_COLUMNS.items():
        write(out / f"{name}.csv", ["from", "to", *columns], split[name])
        counts[name] = len(split[name])
    return counts


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=here / "data",
        help="Where to write (default: data/ beside this file).",
    )
    out = parser.parse_args().out.resolve()
    raw = (
        out / ".raw"
    )  # kept apart: a folder load reads only <Type>.csv files, never a directory
    raw.mkdir(parents=True, exist_ok=True)
    staging = out.parent / f".{out.name}.staging"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    counts = build(
        fetch("air-routes-latest-nodes.csv", raw),
        fetch("air-routes-latest-edges.csv", raw),
        staging,
    )
    for item in staging.iterdir():
        item.replace(out / item.name)
    staging.rmdir()
    for name, n in counts.items():
        print(f"{name:20} {n:>7,}")
    print(f"{'total':20} {sum(counts.values()):>7,}   written to {out}")


if __name__ == "__main__":
    main()
