"""Access refusals, each with a stable ``code`` and, in ``extra``, the policy and the side that refused."""

import uuid
from typing import ClassVar

from invana.backend.core.errors import Conflict, InvanaError, NotFound, PermissionDenied, ValidationFailed


class Refused(PermissionDenied):
    """A step the gateway refused; ``extra`` names the policy, the side (job · cap · people · settings) and the
    field, path or tool, and the connection when a switch or a cap of one is what refused."""

    code: ClassVar[str] = "access.refused"
    title: ClassVar[str] = "Refused by an access policy"

    def __init__(
        self,
        detail: str,
        *,
        side: str | None = None,
        policy_id: uuid.UUID | None = None,
        policy: str | None = None,
        target: str | None = None,
        connection_id: uuid.UUID | None = None,
        tab: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.extra = {
            k: v
            for k, v in {
                "side": side,
                "policy_id": str(policy_id) if policy_id else None,
                "policy": policy,
                "target": target,
                "connection_id": str(connection_id) if connection_id else None,
                "tab": tab,
            }.items()
            if v is not None
        }


class NoJob(Refused):
    """The agent has no policy attached as its job, so it sees nothing."""

    code = "access.no_job"
    title = "The agent has no job"


class NoCap(Refused):
    """The destination has no policy attached as its cap, so nothing is sent there."""

    code = "access.no_cap"
    title = "The destination has no cap"


class FieldRefused(Refused):
    """A field the step needs is Hidden or Sealed to it."""

    code = "access.field"
    title = "A field is hidden"


class AccessHidden(Refused):
    """A model or type the person sees that the run's job or cap keeps from its LLM; the LLM reads it as not found."""

    code = "access.hidden"
    title = "Hidden from the LLM"


class PathRefused(Refused):
    """A path the step reads or writes is beyond its access."""

    code = "access.path"
    title = "A path is out of reach"


class ToolDenied(Refused):
    """A tool is off in Settings or ``deny`` in the job."""

    code = "access.tool_denied"
    title = "The tool is denied"


class ToolAsk(Refused):
    """A tool is ``ask`` in the job and the caller is outside Invana, so no one can be asked."""

    code = "access.tool_ask"
    title = "No one to ask"


class RequestDenied(Refused):
    """The person denied a call the job asks them about."""

    code = "access.request_denied"
    title = "The person denied it"


class RequestExpired(Refused):
    """The person did not decide a call the job asks them about in time."""

    code = "access.request_expired"
    title = "Not decided in time"


class Leak(Refused):
    """What would be sent holds a value its level keeps back."""

    code = "access.leak"
    title = "A value would leak"


class SelfTarget(Refused):
    """A proposal step that targets the proposing agent, its job, or attaches a policy to it."""

    code = "access.self"
    title = "An agent never changes itself"


class LogUnavailable(InvanaError):
    """The step could not be written, so it is not sent."""

    status = 503
    code = "access.log_unavailable"
    title = "The step log is unavailable"


class PolicyNotFound(NotFound):
    """No such policy."""

    code = "policy.not_found"


class PolicyInvalid(ValidationFailed):
    """A policy that cannot be saved as given."""

    code = "policy.invalid"


class ActivityTooMany(ValidationFailed):
    """An export that matches more steps than one file holds."""

    code = "activity.too_many"


class PolicyInUse(Conflict):
    """A policy that is attached cannot be deleted, and the built-in one cannot be changed."""

    code = "policy.in_use"


class GainsChanged(Conflict):
    """Who gains from a change is not what the person confirmed, so nothing is saved."""

    code = "policy.gains_changed"
    title = "Who gains has changed"


class FileNotText(ValidationFailed):
    """A file whose bytes are not UTF-8 text, so an LLM is not given it."""

    code = "files.not_text"


class FileTooLarge(ValidationFailed):
    """A file over what one read or write takes."""

    code = "files.too_large"


class FileChangedSince(Conflict):
    """The path no longer holds what the agent wrote, so its write is not undone."""

    code = "files.changed_since"
