#!/usr/bin/env python3
"""Fetch the BTS T-100 segment data and write it as the files ``invana loads create`` reads.

Source: the US Department of Transportation's Bureau of Transportation Statistics, TranStats table
*T-100 Segment (All Carriers)*, https://www.transtats.bts.gov (a US Government work, public domain).
Domestic and international flights reported by US and foreign carriers, one row per carrier, airport
pair, aircraft type and month. TranStats answers a download form, not a file at a fixed address, so the
table is read as it stands and nothing is pinned; ``prepare.py`` prints the latest month the Bureau
says it holds. Nothing is committed from it: this writes ``data/<Type>.csv`` for each type of the
model in ``model/bts-t100.linkml.yaml``, nodes before edges, named so a folder load finds them.

What it changes:

- a row is one carrier, airport pair, aircraft type and month; a *service* is one carrier on one
  ordered airport pair for the whole year, so departures, seats, passengers and freight are summed;
- only scheduled passenger service (``CLASS`` = ``F``) is kept;
- a service with fewer than ``FLOOR`` departures in the year is left out, and an airport no kept
  service touches is not written;
- an edge cannot carry a third end, so a carrier operates a service and a service departs from and
  arrives at an airport.

If the form changes and the download fails, save the table's zip from the TranStats page yourself and
pass it with ``--source``. Standard library only, so any Python 3.10 or later runs it. Safe to re-run:
``data/`` is replaced only when every file was written, and a downloaded zip is kept in ``data/.raw``.

    python3 demos/bts-t100/prepare.py [--year 2025] [--source file.zip] [--out demos/bts-t100/data]
"""

from __future__ import annotations

import argparse
import csv
import html
import http.cookiejar
import io
import re
import shutil
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

PAGE = "https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ=FMG&QO_fu146_anzr=Nv4%20Pn44vr45"
FIELDS = [
    "UNIQUE_CARRIER",
    "UNIQUE_CARRIER_NAME",
    "ORIGIN",
    "DEST",
    "ORIGIN_CITY_NAME",
    "DEST_CITY_NAME",
    "ORIGIN_COUNTRY",
    "DEST_COUNTRY",
    "YEAR",
    "MONTH",
    "CLASS",
    "DEPARTURES_PERFORMED",
    "SEATS",
    "PASSENGERS",
    "FREIGHT",
    "DISTANCE",
]
FLOOR = 12  # departures a service needs in the year to be kept
CAP = 100_000  # records; above it, raise FLOOR
COLUMNS = {
    "carrier": ["code", "name"],
    "airport": ["code", "city", "country"],
    "service": ["id", "year", "departures", "distance", "seats", "passengers", "freight"],
    "operates": ["from", "to"],
    "departs_from": ["from", "to"],
    "arrives_at": ["from", "to"],
}
SUMS = ["DEPARTURES_PERFORMED", "SEATS", "PASSENGERS", "FREIGHT"]


def download(year: int) -> tuple[bytes, str]:
    """The table's zip for ``year``, and the latest month the Bureau says it holds."""
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    headers = {"User-Agent": "Mozilla/5.0 (compatible; invana-demo-prepare)", "Referer": PAGE}
    page = opener.open(urllib.request.Request(PAGE, headers=headers), timeout=60).read().decode("utf-8", "ignore")
    hidden = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="(__\w+)" id="\w+" value="([^"]*)"', page)}
    missing = [f for f in FIELDS if f'name="{f}"' not in page]
    if "__VIEWSTATE" not in hidden or missing:
        sys.exit(f"The TranStats form changed (missing {missing or '__VIEWSTATE'}); pass the table's zip with --source.")
    latest = re.search(r"Latest Available Data:\s*([A-Za-z]+ \d{4})", page)
    form = {**hidden, "cboGeography": "All", "cboYear": str(year), "cboPeriod": "All", "chkDownloadZip": "on", "btnDownload": "Download"}
    form.update({f: "on" for f in FIELDS})
    body = urllib.parse.urlencode(form).encode()
    answer = opener.open(urllib.request.Request(PAGE, data=body, headers=headers), timeout=600).read()
    if answer[:2] != b"PK":
        sys.exit("TranStats did not answer with a zip; save the table's zip yourself and pass it with --source.")
    return answer, latest.group(1) if latest else "unknown"


def table(blob: bytes) -> list[dict[str, str]]:
    """The rows of the CSV inside the zip, or of the CSV itself."""
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            names = [n for n in archive.namelist() if n.lower().endswith(".csv") and "documentation" not in n.lower()]
            if len(names) != 1:
                sys.exit(f"Expected one data CSV in the zip, found {names}.")
            blob = archive.read(names[0])
    reader = csv.DictReader(io.StringIO(blob.decode("utf-8-sig")))
    gone = [f for f in FIELDS if f not in (reader.fieldnames or [])]
    if gone:
        sys.exit(f"The table no longer has {gone}; the source changed shape.")
    return list(reader)


def number(text: str) -> float:
    return float(text) if text and text.strip() else 0.0


def build(rows: list[dict[str, str]], year: int, out: Path) -> dict[str, int]:
    """Write every type's file into ``out``; the number of records in each."""
    if {r["YEAR"] for r in rows} != {str(year)}:
        sys.exit(f"The table holds years {sorted({r['YEAR'] for r in rows})}, not only {year}.")
    months = {int(r["MONTH"]) for r in rows}
    if months != set(range(1, 13)):
        sys.exit(f"{year} has months {sorted(months)}; a service is a whole year, so it must have all twelve.")
    sums: dict[tuple[str, str, str], list[float]] = {}
    distance: dict[tuple[str, str, str], float] = {}
    carriers: dict[str, str] = {}
    places: dict[str, tuple[str, str]] = {}
    for r in rows:
        if r["CLASS"] != "F":
            continue
        key = (r["UNIQUE_CARRIER"], r["ORIGIN"], r["DEST"])
        total = sums.setdefault(key, [0.0] * len(SUMS))
        for i, name in enumerate(SUMS):
            total[i] += number(r[name])
        distance[key] = max(distance.get(key, 0.0), number(r["DISTANCE"]))
        carriers[key[0]] = r["UNIQUE_CARRIER_NAME"]
        places.setdefault(r["ORIGIN"], (r["ORIGIN_CITY_NAME"], r["ORIGIN_COUNTRY"]))
        places.setdefault(r["DEST"], (r["DEST_CITY_NAME"], r["DEST_COUNTRY"]))
    kept = sorted(k for k, t in sums.items() if t[0] >= FLOOR)
    used_carriers = sorted({k[0] for k in kept})
    used_airports = sorted({k[1] for k in kept} | {k[2] for k in kept})
    services = []
    for k in kept:
        dep, seats, pax, freight = (int(round(v)) for v in sums[k])
        services.append(
            {"id": f"{year}-{k[0]}-{k[1]}-{k[2]}", "year": year, "departures": dep, "distance": int(round(distance[k])),
             "seats": seats, "passengers": pax, "freight": freight, "carrier": k[0], "origin": k[1], "dest": k[2]}
        )
    if len({s["id"] for s in services}) != len(services):
        sys.exit("A service id repeats; the load would merge two services.")
    files = {
        "carrier": [{"code": c, "name": carriers[c]} for c in used_carriers],
        "airport": [{"code": a, "city": places[a][0], "country": places[a][1]} for a in used_airports],
        "service": services,
        "operates": [{"from": s["carrier"], "to": s["id"]} for s in services],
        "departs_from": [{"from": s["id"], "to": s["origin"]} for s in services],
        "arrives_at": [{"from": s["id"], "to": s["dest"]} for s in services],
    }
    total = sum(len(v) for v in files.values())
    if total > CAP:
        sys.exit(f"{total:,} records is over the {CAP:,} cap; raise FLOOR (now {FLOOR}) and say so in the README.")
    for name, records in files.items():
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS[name], extrasaction="ignore")
            writer.writeheader()
            writer.writerows(records)
    return {name: len(records) for name, records in files.items()}


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--year", type=int, default=2025, help="Calendar year (default: 2025).")
    parser.add_argument("--source", type=Path, help="A zip or CSV saved from TranStats, instead of downloading.")
    parser.add_argument("--out", type=Path, default=here / "data", help="Where to write (default: data/ beside this file).")
    args = parser.parse_args()
    out = args.out.resolve()
    raw = out / ".raw"  # kept apart: a folder load reads only <Type>.csv files, never a directory
    raw.mkdir(parents=True, exist_ok=True)
    latest = "from --source"
    if args.source:
        blob = args.source.read_bytes()
    else:
        cached = raw / f"T_T100_SEGMENT_ALL_CARRIER_{args.year}.zip"
        if cached.exists():
            blob, latest = cached.read_bytes(), "from the kept download"
        else:
            blob, latest = download(args.year)
            cached.write_bytes(blob)
    staging = out.parent / f".{out.name}.staging"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    counts = build(table(blob), args.year, staging)
    for item in staging.iterdir():
        item.replace(out / item.name)
    staging.rmdir()
    for name, n in counts.items():
        print(f"{name:20} {n:>7,}")
    print(f"{'total':20} {sum(counts.values()):>7,}   written to {out}")
    print(f"TranStats latest available data: {latest}")


if __name__ == "__main__":
    main()
