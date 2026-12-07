"""Domain errors: every expected failure, with the HTTP status that suits it.

The services report every expected failure ("this folder does not exist",
"this name is taken", "the file is too large"...) by raising one of the
exceptions below. They never build an HTTP response: a status code is a
web concern, and the same service could be called from a script or a
background job.

Each class carries the HTTP status that suits it, and every instance a
message meant for the user. ``app/core/error_handlers.py`` installs ONE
FastAPI exception handler that turns any of them into::

    HTTP <status_code>
    {"detail": "<message>"}

which is exactly the shape of FastAPI's own ``HTTPException`` answers, so
the web interface reads both the same way.

Why one handler instead of try/except in each route (v0.7): before, the
routers had 22 ``except XxxError`` blocks mapping exceptions to status
codes by hand. Forgetting one case turned a user mistake into a 500 error;
the same error could get two different codes in two routes. Now the
mapping is declared once, next to the error itself (ADR 0009).

This file imports nothing from FastAPI on purpose: the services import it,
and they must not depend on the web framework (checked by import-linter).
The status is a plain number (``http.HTTPStatus``, standard library): a
pragmatic compromise, documented in ADR 0009.

Choosing the class of a new error:

=========================  ======  ==========================================
Class                      Status  Meaning
=========================  ======  ==========================================
BadRequestError            400     The request cannot be processed as sent
UnauthorizedError          401     Not signed in, or wrong credentials
NotFoundError              404     Missing, OR owned by someone else (IDOR)
ConflictError              409     Contradicts the current state (name taken)
TooLargeError              413     Bigger than an accepted limit
InvalidInputError          422     Well-formed, but breaks a business rule
ServerError                500     Our side failed; details only in the logs
ServiceUnavailableError    503     A dependency (the AI engine) is down
InsufficientStorageError   507     Not enough disk space
=========================  ======  ==========================================
"""

from http import HTTPStatus


class DomainError(Exception):
    """Base class of every expected, user-facing failure.

    ``message`` is shown to the user as is: it must never contain internal
    details (SQL, file paths, stack traces).
    """

    status_code: HTTPStatus = HTTPStatus.BAD_REQUEST
    # Extra HTTP headers of the answer, if the status needs one (e.g. a 401
    # must say which authentication scheme to use: WWW-Authenticate).
    headers: dict[str, str] | None = None

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UnauthorizedError(DomainError):
    """The caller is not (or no longer) signed in. RFC 6750: a 401 names the
    authentication scheme the client should use."""

    status_code = HTTPStatus.UNAUTHORIZED
    headers = {"WWW-Authenticate": "Bearer"}  # read-only: never modified, shared by every instance


class BadRequestError(DomainError):
    status_code = HTTPStatus.BAD_REQUEST


class NotFoundError(DomainError):
    """The resource does not exist OR belongs to another user.

    The two cases are deliberately reported the same way: answering 403
    for someone else's id would confirm that the id exists (IDOR, see
    docs/ARCHITECTURE.md §4.11).
    """

    status_code = HTTPStatus.NOT_FOUND


class ConflictError(DomainError):
    status_code = HTTPStatus.CONFLICT


class TooLargeError(DomainError):
    status_code = HTTPStatus.CONTENT_TOO_LARGE


class InvalidInputError(DomainError):
    status_code = HTTPStatus.UNPROCESSABLE_CONTENT


class ServerError(DomainError):
    status_code = HTTPStatus.INTERNAL_SERVER_ERROR


class ServiceUnavailableError(DomainError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE


class InsufficientStorageError(DomainError):
    status_code = HTTPStatus.INSUFFICIENT_STORAGE
