"""Graph Data's own errors, each with a stable ``code`` for problem+json."""

from invana.backend.core.errors import ValidationFailed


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
