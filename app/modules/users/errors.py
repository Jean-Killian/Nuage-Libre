"""Domain errors of the users module.

Each one inherits the HTTP status of its parent (``app/core/errors.py``)
and carries the message shown to the user. The routers no longer translate
them: the single handler of ``app.core.errors`` does.
"""

from app.core.errors import BadRequestError, ConflictError, NotFoundError, UnauthorizedError

# Same message for an unknown username, a wrong password and a deactivated
# account (see InvalidCredentialsError): nothing to learn from the answer.
INVALID_CREDENTIALS = "Invalid username or password."


class InvalidCredentialsError(UnauthorizedError):
    """Unknown username, wrong password or deactivated account (401).

    ONE error for the three cases, on purpose: telling them apart ("this
    user does not exist") would let anyone list the valid usernames.
    """

    def __init__(self) -> None:
        super().__init__(INVALID_CREDENTIALS)


class WrongPasswordError(BadRequestError):
    """The current password given to change it is not the right one.

    400, not 401: the session itself is valid; a 401 would make the
    interface believe it expired and show the login screen.
    """

    def __init__(self) -> None:
        super().__init__("The current password is incorrect.")


class UsernameTakenError(ConflictError):
    """Another account already uses this username."""

    def __init__(self) -> None:
        super().__init__("This username is already taken.")


class UserNotFoundError(NotFoundError):
    """No account has this id."""

    def __init__(self) -> None:
        super().__init__("Account not found.")


class SelfLockoutError(ConflictError):
    """An administrator tried to deactivate or demote their own account."""

    def __init__(self) -> None:
        super().__init__("You cannot deactivate your own account or remove your own administrator role.")


class InitialAdminError(Exception):
    """The initial administrator cannot be created (see UserService.ensure_initial_admin).

    Not a DomainError: it never reaches an HTTP client. It stops the server
    at startup with a clear message (a server nobody can use is better
    stopped than silently running).
    """
