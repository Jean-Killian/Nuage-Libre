"""Business logic of user accounts: sign-in, passwords, administration.

Transactions and slow hashing
-----------------------------
Argon2 takes tens of milliseconds by design (``app/security.py``). It is
always computed OUTSIDE a database transaction: a transaction holds one of
the few pooled PostgreSQL connections, and keeping it busy while the CPU
hashes would make other requests wait for a connection for nothing. Each
operation is therefore "read (short transaction) -> hash -> write (short
transaction)".

Rules enforced here (and why)
-----------------------------
- No public sign-up: accounts are created by an administrator only (the
  router requires the admin role). A private cloud on a home server must
  not let anyone who reaches it create an account.
- An administrator cannot deactivate their own account nor remove their
  own admin role. As the caller is always an active administrator, this
  guarantees at least one administrator always remains: the application
  can never lock itself out.
- Deactivating an account, resetting or changing its password increments
  ``token_version``: every session token issued before is refused at once
  (see ``app/auth.py``).
"""

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LOCKED_PASSWORD_HASH, Role, User
from app.repositories.user_repository import UserRepository
from app.security import hash_password, verify_password
from app.services.account_policy import normalize_username

logger = logging.getLogger(__name__)


class InvalidCredentialsError(Exception):
    """Unknown username, wrong password or deactivated account.

    ONE error for the three cases, on purpose: telling them apart ("this
    user does not exist") would let anyone list the valid usernames.
    """


class WrongPasswordError(Exception):
    """The current password given to change it is not the right one."""


class UsernameTakenError(Exception):
    """Another account already uses this username."""


class UserNotFoundError(Exception):
    """No account has this id."""


class SelfLockoutError(Exception):
    """An administrator tried to deactivate or demote their own account."""


class InitialAdminError(Exception):
    """The initial administrator cannot be created (see ensure_initial_admin)."""


@dataclass(frozen=True)
class UserChanges:
    """What an administrator asks to change on an account (None = unchanged)."""

    display_name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = None


class UserService:
    # ----------------------------------------------------------------- login
    async def authenticate(self, session: AsyncSession, username: str, password: str) -> User:
        """Return the account if ``username`` / ``password`` are right.

        Raises InvalidCredentialsError otherwise. The time taken does not
        depend on whether the username exists (see security.verify_password).
        """
        async with session.begin():
            user = await UserRepository(session).get_by_username(normalize_username(username))

        valid, new_hash = await verify_password(password, user.password_hash if user else None)
        # The active flag is checked AFTER the hash, so that a deactivated
        # account answers exactly as slowly as an active one.
        if not valid or user is None or not user.is_active:
            raise InvalidCredentialsError
        if new_hash is not None:
            # Hash produced with weaker parameters than today's: upgraded
            # now, the only moment the clear password is available.
            async with session.begin():
                user.password_hash = new_hash
                session.add(user)
        return user

    async def change_password(
        self, session: AsyncSession, user_id: uuid.UUID, current_password: str, new_password: str
    ) -> User:
        """Change the caller's own password, after checking the current one.

        Asking for the current password means a session left open on a
        shared computer is not enough to take over the account. Returns the
        account, whose ``token_version`` was incremented: the caller must be
        given a new token (the old ones, everywhere, are now refused).
        """
        async with session.begin():
            user = await UserRepository(session).get(user_id)
        if user is None:
            raise UserNotFoundError
        valid, _ = await verify_password(current_password, user.password_hash)
        if not valid:
            raise WrongPasswordError
        new_hash = await hash_password(new_password)
        async with session.begin():
            session.add(user)
            user.password_hash = new_hash
            user.token_version += 1
        logger.info("Password changed for user %s (other sessions revoked).", user.username)
        return user

    # -------------------------------------------------------- administration
    async def list_users(self, session: AsyncSession) -> list[User]:
        async with session.begin():
            return await UserRepository(session).list_all()

    async def create_user(
        self, session: AsyncSession, username: str, display_name: str, password: str, role: Role
    ) -> User:
        """Create an account (values already validated by the schema).

        The username is checked first for a clear answer, and the UNIQUE
        constraint still answers if two requests race for the same name.
        """
        repo = UserRepository(session)
        async with session.begin():
            taken = await repo.get_by_username(username) is not None
        if taken:
            raise UsernameTakenError
        password_hash = await hash_password(password)
        user = User(
            id=uuid.uuid4(),
            username=username,
            display_name=display_name,
            password_hash=password_hash,
            role=role.value,
            is_active=True,
            token_version=0,
        )
        try:
            async with session.begin():
                repo.add(user)
        except IntegrityError as exc:
            if "uq_users_username" in str(exc.orig):
                raise UsernameTakenError from None
            raise
        # created_at is filled by PostgreSQL (server default): read it back.
        async with session.begin():
            await session.refresh(user)
        logger.info("Account %s created with role %s.", username, role.value)
        return user

    async def update_user(
        self, session: AsyncSession, actor_id: uuid.UUID, user_id: uuid.UUID, changes: UserChanges
    ) -> User:
        """Apply an administrator's changes to an account."""
        if user_id == actor_id and (
            changes.is_active is False or (changes.role is not None and changes.role != Role.ADMIN)
        ):
            raise SelfLockoutError
        # Hash before the transaction (slow, see module docstring).
        new_hash = await hash_password(changes.password) if changes.password is not None else None

        async with session.begin():
            user = await UserRepository(session).get(user_id)
            if user is None:
                raise UserNotFoundError
            revoke = False
            if changes.display_name is not None:
                user.display_name = changes.display_name
            if changes.role is not None:
                user.role = changes.role.value
            if changes.is_active is not None:
                revoke |= user.is_active and not changes.is_active
                user.is_active = changes.is_active
            if new_hash is not None:
                user.password_hash = new_hash
                revoke = True
            if revoke:
                # Reactivating the account later will NOT revive the
                # sessions that were open when it was deactivated.
                user.token_version += 1
        logger.info("Account %s updated by %s.", user.username, actor_id)
        return user

    # ------------------------------------------------------- initial admin
    async def ensure_initial_admin(
        self,
        session: AsyncSession,
        seed_user_id: uuid.UUID,
        username: str,
        display_name: str,
        password: str | None,
    ) -> str:
        """Make sure at least one administrator can sign in (run at startup).

        Returns what happened: "existing", "claimed" or "created".

        - An active administrator with a real password exists: nothing to
          do. The values of .env are then IGNORED, so editing .env can
          never silently reset the password of an existing account.
        - Otherwise, if the seed account (the v0.5 Ghost User, which owns
          every conversation, file and folder created before v0.6) is still
          locked, it BECOMES the administrator: same id, so all the existing
          data is attached to the administrator without moving a single row.
        - Otherwise a new administrator account is created.
        """
        repo = UserRepository(session)
        async with session.begin():
            if await repo.count_usable_admins() > 0:
                return "existing"
        if password is None:
            raise InitialAdminError(
                "No administrator can sign in yet. Set NUAGE_ADMIN_USERNAME and NUAGE_ADMIN_PASSWORD "
                "in .env (at least 12 characters), then restart the server."
            )
        password_hash = await hash_password(password)

        try:
            async with session.begin():
                seed = await repo.get(seed_user_id)
                if seed is not None and seed.password_hash == LOCKED_PASSWORD_HASH:
                    seed.username = username
                    seed.display_name = display_name
                    seed.password_hash = password_hash
                    seed.role = Role.ADMIN.value
                    seed.is_active = True
                    seed.token_version += 1
                    outcome = "claimed"
                else:
                    repo.add(
                        User(
                            id=uuid.uuid4(),
                            username=username,
                            display_name=display_name,
                            password_hash=password_hash,
                            role=Role.ADMIN.value,
                            is_active=True,
                            token_version=0,
                        )
                    )
                    outcome = "created"
        except IntegrityError as exc:
            if "uq_users_username" in str(exc.orig):
                raise InitialAdminError(
                    f"No administrator can sign in, and the username {username!r} (NUAGE_ADMIN_USERNAME) "
                    "is already used by another account. Choose another one in .env."
                ) from None
            raise
        return outcome
