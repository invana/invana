#!/usr/bin/env python3
"""Fetch World Bank indicators and write them as the files ``invana loads create`` reads.

Source: the World Bank's World Development Indicators, https://api.worldbank.org (CC BY 4.0).
It is a live API, so nothing is pinned: ``prepare.py`` reads it as it stands and prints the date
the Bank reports as the data's last update. Nothing is committed from it: this writes
``data/<Type>.csv`` for each type of the model in ``model/world-bank.linkml.yaml``, nodes
before edges, named so a folder load finds them.

What it changes:

- the Bank lists aggregates (``World``, ``Euro area``) beside countries: left out;
- a reading names its country by three-letter code, a loader wants the two-letter ``code``: translated;
- a country with no value for a year has no reading for it: nothing is filled in;
- the five indicators' names and units are fixed below, not read from the API.

Standard library only, so any Python 3.10 or later runs it. Safe to re-run: ``data/`` is replaced
only when every file was written.

    python3 demos/world-bank/prepare.py [--out demos/world-bank/data]
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.worldbank.org/v2/"
YEARS = "2015:2024"
INDICATORS = {  # code -> (name, unit)
    "SP.POP.TOTL": ("Population, total", "people"),
    "NY.GDP.MKTP.CD": ("GDP", "US dollars"),
    "NY.GDP.PCAP.CD": ("GDP per capita", "US dollars per person"),
    "ST.INT.ARVL": ("International tourism, number of arrivals", "arrivals"),
    "IS.AIR.PSGR": ("Air transport, passengers carried", "passengers"),
}
COLUMNS = {
    "country": ["code", "iso3", "name", "region", "income_level", "capital", "lat", "lon"],
    "indicator": ["code", "name", "unit"],
    "reading": ["id", "year", "value"],
    "has_reading": ["from", "to"],
    "for_indicator": ["from", "to"],
}


def get(path: str) -> list:
    """The JSON the API answers for ``path``, retried twice: the API is slow now and then."""
    url = API + path
    for attempt in (1, 2, 3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "invana-demo-prepare"})
            with urllib.request.urlopen(request, timeout=60) as response:
                body = json.load(response)
            if not isinstance(body, list) or len(body) < 2 or not isinstance(body[1], list):
                sys.exit(f"{url} did not answer with rows: {str(body)[:200]}")
            return body
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
            time.sleep(2 * attempt)
    raise AssertionError("unreachable")


def need(row: dict, *path: str) -> object:
    """``row[path...]``, or stop naming the field: a renamed source field must never become a blank."""
    value: object = row
    for step in path:
        if not isinstance(value, dict) or step not in value:
            sys.exit(f"The API no longer has {'.'.join(path)!r}; the source changed shape.")
        value = value[step]
    return value


def number(text: str) -> str:
    """A coordinate as the API gives it, or empty."""
    return text.strip() if text and text.strip() else ""


def countries() -> list[dict[str, str]]:
    """The Bank's countries, aggregates left out."""
    meta, rows = get("country?format=json&per_page=400")
    if meta["pages"] != 1:
        sys.exit("The country list no longer fits one page.")
    out = []
    for row in rows:
        if need(row, "region", "value") == "Aggregates":
            continue
        out.append(
            {
                "code": need(row, "iso2Code"),
                "iso3": need(row, "id"),
                "name": need(row, "name"),
                "region": need(row, "region", "value").strip(),
                "income_level": need(row, "incomeLevel", "value"),
                "capital": need(row, "capitalCity"),
                "lat": number(need(row, "latitude")),
                "lon": number(need(row, "longitude")),
            }
        )
    return out


def readings(iso2_of: dict[str, str]) -> tuple[list[dict[str, str]], str]:
    """Every non-empty reading of the five indicators for the countries; and the data's last update."""
    out: list[dict[str, str]] = []
    updated = ""
    for code in INDICATORS:
        meta, rows = get(f"country/all/indicator/{code}?format=json&per_page=20000&date={YEARS}")
        if meta["pages"] != 1:
            sys.exit(f"{code} no longer fits one page.")
        updated = max(updated, str(meta.get("lastupdated", "")))
        for row in rows:
            iso2 = iso2_of.get(need(row, "countryiso3code"))
            value = need(row, "value")
            if iso2 is None or value is None:
                continue
            year = need(row, "date")
            out.append(
                {
                    "id": f"{iso2}-{code}-{year}",
                    "year": year,
                    "value": repr(value),
                    "country": iso2,
                    "indicator": code,
                }
            )
    return out, updated


def write(path: Path, columns: list[str], records: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)


def build(out: Path) -> tuple[dict[str, int], str]:
    """Write every type's file into ``out``; the number of records in each, and the source's date."""
    places = countries()
    if len({c["code"] for c in places}) != len(places):
        sys.exit("A country code repeats; the load would merge two countries.")
    found, updated = readings({c["iso3"]: c["code"] for c in places})
    if len({r["id"] for r in found}) != len(found):
        sys.exit("A reading repeats; the load would merge two readings.")
    indicators = [{"code": c, "name": n, "unit": u} for c, (n, u) in INDICATORS.items()]
    write(out / "country.csv", COLUMNS["country"], places)
    write(out / "indicator.csv", COLUMNS["indicator"], indicators)
    write(out / "reading.csv", COLUMNS["reading"], found)
    write(out / "has_reading.csv", COLUMNS["has_reading"], [{"from": r["country"], "to": r["id"]} for r in found])
    write(out / "for_indicator.csv", COLUMNS["for_indicator"], [{"from": r["id"], "to": r["indicator"]} for r in found])
    counts = {name: len(rows) for name, rows in (("country", places), ("indicator", indicators), ("reading", found))}
    counts["has_reading"] = counts["for_indicator"] = len(found)
    return counts, updated


def main() -> None:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=here / "data", help="Where to write (default: data/ beside this file).")
    out = parser.parse_args().out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = out.parent / f".{out.name}.staging"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    counts, updated = build(staging)
    out.mkdir(parents=True, exist_ok=True)
    for item in staging.iterdir():
        item.replace(out / item.name)
    staging.rmdir()
    for name, n in counts.items():
        print(f"{name:20} {n:>7,}")
    print(f"{'total':20} {sum(counts.values()):>7,}   written to {out}")
    print(f"World Bank data last updated {updated}")


if __name__ == "__main__":
    main()
