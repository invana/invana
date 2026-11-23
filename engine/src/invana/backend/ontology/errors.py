"""The ontology's own errors, each with a stable ``code`` for problem+json."""

from invana.backend.core.errors import Conflict, InvanaError, ValidationFailed


class VersionInvalid(ValidationFailed):
    """A draft cannot be published as it stands; the detail lists why."""

    code = "version.invalid"
    title = "Version not valid"


class VersionNotDraft(Conflict):
    """Only a draft changes, and the model has none, or the version asked for is not one."""

    code = "version.not_draft"
    title = "Not a draft"


class PublishChangeFailed(InvanaError):
    """The database refused an index or constraint change; the version stays a draft."""

    status = 502
    code = "publish.change_failed"
    title = "Database change failed"


class PublishPrecheckFailed(ValidationFailed):
    """The data breaks a uniqueness constraint publish would create; nothing in the database changed."""

    code = "publish.precheck_failed"
    title = "Data breaks a constraint"


class StitchInvalid(ValidationFailed):
    """A stitch cannot be declared as asked; the detail says why."""

    code = "stitch.invalid"
    title = "Stitch not valid"


class WorldInvalid(ValidationFailed):
    """A World cannot be saved as asked; the detail says why."""

    code = "world.invalid"
    title = "World not valid"
