"""The errors the backend raises on purpose.

Each class fixes its HTTP status, a stable machine-readable ``code`` and a
human ``title``; the message it is raised with becomes the ``detail``. The API
turns any of them into an RFC 9457 problem+json response::

    raise NotFound(f"No graph named {name!r}.")
"""

from typing import Any, ClassVar


class InvanaError(Exception):
    """Base of every deliberate error; also the generic 500."""

    status: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"
    title: ClassVar[str] = "Internal error"
    headers: ClassVar[dict[str, str]] = {}  # added to the HTTP response

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail
        self.recorded = False  # already written to the access record by whoever raised it
        self.extra: dict[str, Any] = {}  # more members of the problem+json body


class NotAuthenticated(InvanaError):
    """The caller did not prove who they are."""

    status = 401
    code = "not_authenticated"
    title = "Not authenticated"
    headers: ClassVar[dict[str, str]] = {"WWW-Authenticate": "Bearer"}


class PermissionDenied(InvanaError):
    """The caller is known but may not do this."""

    status = 403
    code = "permission_denied"
    title = "Permission denied"


class PasswordChangeRequired(PermissionDenied):
    """The operator set this user's password; they change it before anything else."""

    code = "password_change_required"
    title = "Password change required"


class NotFound(InvanaError):
    """The thing asked for does not exist, or the caller may not see it."""

    status = 404
    code = "not_found"
    title = "Not found"


class Conflict(InvanaError):
    """The request clashes with the current state, such as a duplicate name."""

    status = 409
    code = "conflict"
    title = "Conflict"


class LastAdmin(Conflict):
    """The change would leave the install with no active platform admin."""

    code = "last_admin"
    title = "Last admin"


class ValidationFailed(InvanaError):
    """The input is well-formed but not acceptable."""

    status = 422
    code = "validation_failed"
    title = "Validation failed"


class SourceUnavailable(InvanaError):
    """A data source Invana connects to could not be reached."""

    status = 502
    code = "source_unavailable"
    title = "Source unavailable"


class SourceRefused(InvanaError):
    """A data source answered, with an error: a query it cannot run, credentials it does not accept."""

    status = 502
    code = "source_refused"
    title = "Source refused the request"


class NotReady(InvanaError):
    """A dependency Invana needs, such as the database, is unreachable."""

    status = 503
    code = "not_ready"
    title = "Not ready"


class UsernameTaken(Conflict):
    """The username is another user's, or one another user gave up and keeps reserved."""

    code = "username_taken"
    title = "Username taken"


class EmailTaken(Conflict):
    """The email is another user's."""

    code = "email_taken"
    title = "Email taken"


class UsernameRenameLimit(InvanaError):
    """A user renamed themselves less than 30 days ago."""

    status = 429
    code = "username_rename_limit"
    title = "Renamed too recently"
