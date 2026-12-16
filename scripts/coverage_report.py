"""Roll every coverage output up into one markdown page, `coverage/index.md`.

Reads what the test runs already wrote — nothing here runs a test:

| Area | Source |
|---|---|
| Engine, per module | `engine/coverage/coverage.xml` |
| Connectors | `connectors/*/*/coverage/coverage.xml` |
| Studio, per app and package | `studio/coverage/coverage-summary.json` |

Run it with `make coverage-report`. An area whose file is missing is listed as "not run".
"""

import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "coverage" / "index.md"

Row = tuple[str, int, int, int, int]


def pct(covered: int, total: int) -> str:
    return f"{100 * covered / total:.1f}%" if total else "-"


def table(rows: list[Row]) -> list[str]:
    """Rows are (name, lines covered, lines total, branches covered, branches total)."""
    out = ["| Name | Lines | Covered / total | Branches |", "|---|---|---|---|"]
    for name, lc, lt, bc, bt in sorted(rows):
        out.append(f"| {name} | {pct(lc, lt)} | {lc} / {lt} | {pct(bc, bt)} |")
    lc, lt, bc, bt = (sum(r[i] for r in rows) for i in (1, 2, 3, 4))
    out.append(f"| **Total** | **{pct(lc, lt)}** | {lc} / {lt} | {pct(bc, bt)} |")
    return out


def branches(line: ET.Element) -> tuple[int, int]:
    """The (covered, total) branches of one Cobertura line, from `condition-coverage="50% (1/2)"`."""
    cond = line.get("condition-coverage", "")
    if line.get("branch") != "true" or "(" not in cond:
        return 0, 0
    covered, total = cond.split("(")[-1].rstrip(")").split("/")
    return int(covered), int(total)


def cobertura(path: Path, depth: int) -> list[Row]:
    """Group a Cobertura file by the first `depth` path parts under the package."""
    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for cls in ET.parse(path).getroot().iter("class"):
        parts = Path(cls.get("filename", "")).parts
        parts = parts[parts.index("invana") + 1 :] if "invana" in parts else parts
        name = (
            "/".join(parts[:depth])
            if depth and len(parts) > depth
            else (parts[0] + " (root files)" if parts else "(root)")
        )
        if depth == 0:
            name = "all"
        lines = cls.findall("./lines/line")
        g = groups[name]
        g[0] += sum(1 for line in lines if int(line.get("hits", 0)) > 0)
        g[1] += len(lines)
        for line in lines:
            covered, total = branches(line)
            g[2] += covered
            g[3] += total
    return [(n, *g) for n, g in groups.items()]


def studio(path: Path) -> list[Row]:
    """Group Vitest's json-summary by app or package, logic (`.ts`) apart from screens (`.tsx`)."""
    groups: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for file, m in json.loads(path.read_text()).items():
        if file == "total":
            continue
        parts = Path(file).parts
        i = max(parts.index(k) for k in ("apps", "packages") if k in parts)
        name = "/".join(parts[i : i + 2]) + (
            " · screens .tsx" if file.endswith(".tsx") else " · logic .ts"
        )
        g = groups[name]
        g[0] += m["lines"]["covered"]
        g[1] += m["lines"]["total"]
        g[2] += m["branches"]["covered"]
        g[3] += m["branches"]["total"]
    return [(n, *g) for n, g in groups.items()]


def main() -> int:
    md = [
        "# Coverage",
        "",
        "Built by `make coverage-report` from the last test runs.",
        "",
    ]

    md += ["## Engine · per module", ""]
    xml = ROOT / "engine/coverage/coverage.xml"
    if xml.exists():
        md += table(cobertura(xml, 2)) + [
            "",
            "Detail: `engine/coverage/html/index.html`",
            "",
        ]
    else:
        md += ["Not run — `make engine-test`.", ""]

    md += ["## Studio · per app and package", ""]
    summary = ROOT / "studio/coverage/coverage-summary.json"
    if summary.exists():
        md += table(studio(summary)) + ["", "Detail: `studio/coverage/index.html`", ""]
    else:
        md += ["Not run — `make studio-test`.", ""]

    md += ["## Connectors", ""]
    rows: list[Row] = []
    for xml in sorted(ROOT.glob("connectors/*/*/coverage/coverage.xml")):
        rows += [(xml.parents[1].name, *r) for _, *r in cobertura(xml, 0)]
    md += (table(rows) if rows else ["Not run — `make connectors-coverage`."]) + [""]

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(md))
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
