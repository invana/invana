"""What the stages of one load hand each other.

Band 2, deliberately. A stage passes the next one tens of thousands of parsed
records, and that working state belongs to the app that parses them — the
runtime only **carries** it, the way ``RunVars.result`` carries a
``QueryResponse`` the graph package owns. Declaring it up in the runtime would
have ``apps`` importing ``runtime`` to describe its own records
(`migration-plan.md` § 4.1).

The split this keeps is `load-data.md` **LD21**: ``${steps.x.y}`` binds what the
catalogue **declares**, which is counts and ids, so those ride the plan and the
records ride here.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class LoadVars:
    """One load's working state. Populated for ``ask_kind = "import"``."""

    #: Where the dataset's files are, and what the run was opened against. The
    #: prologue settled these before the first node ran (**LD20**).
    root: str = ""
    dataset_id: str = ""
    model_id: str = ""
    version_id: str = ""
    #: Identity keys, read from `model.json` when the dataset ships one.
    model_json: dict = field(default_factory=dict)
    # validate_records →
    valid_nodes: dict[str, list[dict]] = field(default_factory=dict)
    valid_edges: dict[str, list[dict]] = field(default_factory=dict)
    #: Edges whose endpoints this dataset does not carry — `stitch` decides.
    deferred: list[dict] = field(default_factory=list)
    #: Accumulated across stages, because a rejection found while stitching
    #: belongs in the same report as one found while validating.
    report: list[dict] = field(default_factory=list)
    total: int = 0
    # write_graph →
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    written: int = 0
