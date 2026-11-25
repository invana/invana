"""The ontology's own errors, each with a stable ``code`` for problem+json."""

import uuid

from invana.backend.core.errors import Conflict, InvanaError, PermissionDenied, ValidationFailed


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


class WorldDenied(PermissionDenied):
    """The caller may not use this World; recorded with the Graph and the World."""

    code = "world.denied"
    title = "World not granted"

    def __init__(self, detail: str, *, graph: str, world_id: uuid.UUID | None) -> None:
        super().__init__(detail)
        self.graph = graph
        self.world_id = world_id  # None: the default World


class GuardrailInvalid(ValidationFailed):
    """A guardrail cannot be saved as asked; the detail says why."""

    code = "guardrail.invalid"
    title = "Guardrail not valid"


class PlanInvalid(ValidationFailed):
    """A QueryPlan breaks the active versions, its World or a guardrail; raised as its first issue's code."""

    code = "plan.invalid"
    title = "Plan not valid"


PLAN_CODES = (
    "plan.unknown_type",
    "plan.unknown_property",
    "plan.unknown_edge",
    "plan.bad_step",
    "plan.bad_filter",
    "plan.out_of_world",
    "plan.guarded",
    "plan.bad_group",
    "plan.bad_measure",
    "plan.bad_order",
)
_PLAN_ERRORS: dict[str, type[PlanInvalid]] = {
    code: type(f"Plan_{code.split('.')[1]}", (PlanInvalid,), {"code": code}) for code in PLAN_CODES
}


class QueryTimeout(InvanaError):
    """The database did not answer a plan or an aggregate within ``INVANA_QUERY_TIMEOUT_S``."""

    status = 504
    code = "plan.timeout"
    title = "Query timed out"


def plan_invalid(code: str, detail: str) -> PlanInvalid:
    """The error for a plan whose first issue has ``code``."""
    return _PLAN_ERRORS.get(code, PlanInvalid)(detail)
