"""Graph Data's own errors, each with a stable ``code`` for problem+json."""

from invana.backend.core.errors import Conflict, NotFound, ValidationFailed


class MappingInvalid(ValidationFailed):
    """A column is mapped to a property the type does not declare, to a column the source lacks, or twice."""

    code = "load.mapping_invalid"
    title = "Mapping not valid"


class NoKeyColumn(ValidationFailed):
    """No column names the records: a node type's key, or an edge type's two ends."""

    code = "load.no_key_column"
    title = "No key column"


class RangeUnsupported(ValidationFailed):
    """The database cannot store a mapped property's range."""

    code = "load.range_unsupported"
    title = "Range not supported here"


class NoActiveVersion(Conflict):
    """The model has no active version to load against."""

    code = "load.no_active_version"
    title = "No active version"


class UnknownType(NotFound):
    """The type is not in the pinned version."""

    code = "load.unknown_type"
    title = "No such type"


class Unreadable(ValidationFailed):
    """The file is not CSV, JSON or JSON Lines, or does not parse."""

    code = "load.unreadable"
    title = "File not readable"


class TooLarge(ValidationFailed):
    """The upload is over ``INVANA_LOAD_MAX_BYTES``, or more rows are typed than ``INVANA_LOAD_BATCH``."""

    status = 413
    code = "load.too_large"
    title = "Too large"


class HandNodeOnly(ValidationFailed):
    """A fix or an add names an edge type; values are typed into node types only."""

    code = "load.hand_node_only"
    title = "Node types only"


class AbstractType(ValidationFailed):
    """A load or record names an abstract type, which has no nodes of its own."""

    code = "load.abstract_type"
    title = "Abstract type"


class NotDraft(Conflict):
    """Only a draft load may be mapped, previewed, run or discarded."""

    code = "load.not_draft"
    title = "Not a draft"


class VersionChanged(Conflict):
    """The model was published since the load pinned its version; mapping it again pins the new one."""

    code = "load.version_changed"
    title = "Version changed"


class LoadBusy(Conflict):
    """Another load into the same type is running."""

    code = "load.busy"
    title = "A load is running"


class NotUndoable(Conflict):
    """A draft, a running load or an undo cannot be undone."""

    code = "load.not_undoable"
    title = "Cannot be undone"


class AlreadyUndone(Conflict):
    """The load is undone, or an undo of it is running."""

    code = "load.already_undone"
    title = "Already undone"


class RecordNotFound(NotFound):
    """No such record of the type, or none the World shows."""

    code = "record.not_found"
    title = "No such record"


class MergeSameRecord(ValidationFailed):
    """The survivor is among the records merged into it, or a record is named twice."""

    code = "merge.same_record"
    title = "One record twice"


class MergeTooMany(ValidationFailed):
    """More than ``MERGE_MAX`` records are merged into one, or none."""

    code = "merge.too_many"
    title = "Too many records"


class MergeNotFound(ValidationFailed):
    """A named key matches no record."""

    code = "merge.not_found"
    title = "No such record"


class MergeOtherEdges(Conflict):
    """A record merged in has edges of a type the pinned version does not declare on its type."""

    code = "merge.other_edges"
    title = "Edges the model does not declare"
