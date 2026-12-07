"""Users module: accounts, sign-in, roles, and the identity of the caller.

Public API: the only names other modules may import from this module.

- ``get_current_user``, ``get_current_user_id``, ``require_admin``,
  ``CurrentUser``: FastAPI dependencies giving the caller's identity (every
  route touching data uses ``Depends(get_current_user_id)``);
- ``GHOST_USER_ID``: the seed account (initial administrator, tests);
- ``Role``: the roles an account can have.

Inside the module: ``router_auth.py`` (/api/auth), ``router_admin.py``
(/api/users), ``service.py``, ``ports.py``, ``repository.py``,
``models.py``, ``schemas.py``, ``policy.py``, ``errors.py``, ``deps.py``,
``bootstrap.py`` (initial administrator at startup).
"""

from app.modules.users.current_user import (
    GHOST_USER_ID,
    CurrentUser,
    get_current_user,
    get_current_user_id,
    require_admin,
)
from app.modules.users.models import Role

__all__ = [
    "GHOST_USER_ID",
    "CurrentUser",
    "Role",
    "get_current_user",
    "get_current_user_id",
    "require_admin",
]
