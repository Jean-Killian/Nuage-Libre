"""Identity of the caller: "on behalf of which user is this request made?"

Part of the users module's PUBLIC API (exported by ``__init__.py``): every
other module gets the caller with ``Depends(get_current_user_id)``. It was
``app/auth.py`` until v0.7.

The seam, kept from v0.5
------------------------
Since v0.5, every route that touches user data declares::

    user_id: uuid.UUID = Depends(get_current_user_id)

and every query filters on that id. In v0.5 the function always returned
the "Ghost User". v0.6 only changed the BODY of this module: it now reads
and verifies a signed session token. The routers, services, repositories
and the tables holding the data did not change, which is exactly what the
seam was designed for.

How a request is authenticated (``get_current_user``)
-----------------------------------------------------
1. Find the token: the ``Authorization: Bearer <token>`` header (scripts,
   API tests, /docs) or else the ``nuage_session`` cookie (the browser).
2. Verify it (``app.core.security.tokens.decode_access_token``): HS256
   signature, expiry, issuer. Anything wrong -> 401, without saying what.
3. Re-read the account in the database (one primary-key lookup,
   ``UserService.find_session_user``) and refuse it if it no longer exists,
   was deactivated, or if the token's version is older than
   ``users.token_version`` (password changed since). This step is what
   makes a stateless JWT revocable immediately.
4. Return a ``CurrentUser``: a frozen snapshot of the account, not an ORM
   object, so later commits or rollbacks of the request's session can
   never change or expire it.

Access control (RBAC) is layered on top:

- ``get_current_user``  -> any signed-in account (401 otherwise);
- ``require_admin``     -> administrators only (403 for a signed-in user:
  they ARE identified, they are just not allowed).

Ownership of data is NOT a role question: even an administrator only sees
their own conversations and files, because every query filters on
``get_current_user_id()``. Another user's resource answers 404 (IDOR
prevention, see app/modules/chat/repository.py).
"""

import uuid
from dataclasses import dataclass
from typing import Final

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.security.tokens import SESSION_COOKIE, decode_access_token
from app.modules.users.deps import get_user_service
from app.modules.users.models import Role
from app.modules.users.service import UserService

# The v0.5 Ghost User, now the "seed account". The migration c3e9a1d4b7f2
# created it and gave it every piece of data; since v0.6 it cannot sign in
# (locked password) until the initial administrator CLAIMS it at startup
# (app/modules/users/bootstrap.py -> UserService.ensure_initial_admin),
# keeping its id, so the existing data becomes the administrator's. The
# SAME literal is frozen in the migration (a migration never imports
# application code); test T-USER-01 checks that both copies stay equal.
GHOST_USER_ID: Final[uuid.UUID] = uuid.UUID("a644871e-8417-4565-91f6-0813f368ff3c")
GHOST_USERNAME: Final[str] = "ghost"

# auto_error=False: a missing header or cookie is not an error by itself
# (the other one may be present); get_current_user decides. Declaring them
# as FastAPI "security schemes" also adds an "Authorize" button to /docs.
bearer_scheme = HTTPBearer(auto_error=False, description="Session token (JWT) from POST /api/auth/token.")
cookie_scheme = APIKeyCookie(
    name=SESSION_COOKIE, auto_error=False, description="Session cookie set by POST /api/auth/login."
)


def _unauthorized() -> HTTPException:
    """A fresh 401 error (an exception object must not be shared between
    concurrent requests: raising it records each request's traceback on it).

    RFC 6750: a 401 tells the client which authentication scheme to use.
    """
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated.",
        headers={"WWW-Authenticate": "Bearer"},
    )


@dataclass(frozen=True)
class CurrentUser:
    """The signed-in account making the request (read-only snapshot)."""

    id: uuid.UUID
    username: str
    display_name: str
    role: Role

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN


async def get_current_user(
    bearer: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    cookie: str | None = Depends(cookie_scheme),
    service: UserService = Depends(get_user_service),
    settings: Settings = Depends(get_settings),
) -> CurrentUser:
    """FastAPI dependency: the authenticated account, or HTTP 401."""
    token = bearer.credentials if bearer is not None else cookie
    if not token:
        raise _unauthorized()
    claims = decode_access_token(token, settings)
    if claims is None:
        raise _unauthorized()

    # A short unit of work of its own, closed before the route runs.
    user = await service.find_session_user(claims.user_id, claims.version)
    if user is None:
        raise _unauthorized()
    return CurrentUser(
        id=user.id, username=user.username, display_name=user.display_name, role=Role(user.role)
    )


async def get_current_user_id(user: CurrentUser = Depends(get_current_user)) -> uuid.UUID:
    """FastAPI dependency: the id of the authenticated account (the seam).

    Every route that reads or writes user-owned data uses it, and passes
    the id down to the repositories, which put it in their WHERE clauses.
    """
    return user.id


async def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """FastAPI dependency: the authenticated account, if it is an administrator.

    401 if not signed in (from get_current_user), 403 if signed in without
    the admin role: the caller is known, the action is just not allowed.
    """
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrators only.")
    return user
