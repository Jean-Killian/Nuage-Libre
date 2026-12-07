"""Startup of the users module: make sure an administrator can sign in.

Called once by the application's lifespan (``app/main.py``) before the
server accepts requests. Until v0.7 this code lived in ``main.py``, and the
values of ``.env`` were checked by ``app/config.py`` (now
``app/core/config.py``); both moved here so that the core (config) does
not depend on the users module's rules.
"""

import logging

from app.core.config import Settings
from app.modules.users.current_user import GHOST_USER_ID
from app.modules.users.errors import InitialAdminError
from app.modules.users.policy import check_password, clean_display_name, clean_username
from app.modules.users.service import UserService

logger = logging.getLogger(__name__)


def _initial_admin_values(settings: Settings) -> tuple[str, str, str | None]:
    """The initial administrator of ``.env``, checked against the rules of
    every other account (``policy.py``): a typo in ``.env`` stops the server
    at startup with a clear message, instead of being discovered at the
    first sign-in. Returns (username, display name, password or None)."""
    password = settings.admin_password.get_secret_value() if settings.admin_password else None
    try:
        username = clean_username(settings.admin_username)
        display_name = clean_display_name(settings.admin_display_name or username)
        if password is not None:
            check_password(password)
    except ValueError as exc:
        raise InitialAdminError(f"Invalid initial administrator in .env (NUAGE_ADMIN_*): {exc}") from None
    return username, display_name, password


async def ensure_initial_admin(settings: Settings, service: UserService) -> None:
    """Make sure an administrator can sign in (see UserService.ensure_initial_admin).

    Raises InitialAdminError, which stops the server with a clear message,
    if nobody could sign in and .env does not say who the administrator is:
    a server nobody can use is better stopped than silently running.
    """
    username, display_name, password = _initial_admin_values(settings)
    outcome = await service.ensure_initial_admin(
        seed_user_id=GHOST_USER_ID, username=username, display_name=display_name, password=password
    )
    if outcome == "claimed":
        logger.warning(
            "Initial administrator %r created from the v0.5 account: it owns all the existing data. "
            "Sign in, then remove NUAGE_ADMIN_PASSWORD from .env.",
            username,
        )
    elif outcome == "created":
        logger.warning(
            "Initial administrator %r created. Sign in, then remove NUAGE_ADMIN_PASSWORD from .env.",
            username,
        )
