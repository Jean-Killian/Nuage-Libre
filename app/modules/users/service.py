"""Business logic of user accounts: sign-in, passwords, administration.

The service depends on PORTS only (``ports.py``): it receives a factory of
units of work and never imports FastAPI, SQLAlchemy or httpx (rule checked
by import-linter). Each ``async with self.uow_factory() as uow`` block is
one short transaction: COMMIT when the block ends normally, ROLLBACK if it
raises (``app.core.db.SqlUnitOfWork``).

Transactions and slow hashing
-----------------------------
Argon2 takes tens of milliseconds by design (``app/core/security/passwords.py``).
It is always computed OUTSIDE a database transaction: a transaction holds
one of the few pooled PostgreSQL connections, and keeping it busy while the
CPU hashes would make other requests wait for a connection for nothing.
Each operation is therefore "read (short unit of work) -> hash -> write
(short unit of work)". An account loaded by the first unit of work is
attached to the second one (``uow.users.add(user)``) before being changed.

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
  (see ``current_user.py``).
"""

import logging
import uuid
from dataclasses import dataclass

from app.core.db import UniqueViolationError
from app.core.security.passwords import hash_password, verify_password
from app.modules.users.errors import (
    InitialAdminError,
    InvalidCredentialsError,
    SelfLockoutError,
    UsernameTakenError,
    UserNotFoundError,
    WrongPasswordError,
)
from app.modules.users.models import LOCKED_PASSWORD_HASH, Role, User
from app.modules.users.policy import normalize_username
from app.modules.users.ports import UsersUnitOfWorkFactory

logger = logging.getLogger(__name__)

# Name of the UNIQUE constraint on users.username (app/modules/users/models.py).
USERNAME_CONSTRAINT = "uq_users_username"


@dataclass(frozen=True)
class UserChanges:
    """What an administrator asks to change on an account (None = unchanged)."""

    display_name: str | None = None
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = None


class UserService:
    def __init__(self, uow_factory: UsersUnitOfWorkFactory) -> None:
        # A factory, not one unit of work: every operation below opens its
        # own short transactions (see the module docstring).
        self.uow_factory = uow_factory

    # --------------------------------------------------------------- session
    async def find_session_user(self, user_id: uuid.UUID, token_version: int) -> User | None:
        """The account a verified session token designates, if it may still
        use it: it exists, is active, and the token was issued for its
        current ``token_version`` (else: None, the caller answers 401).

        This re-check on every request is what makes a stateless JWT
        revocable at once (deactivation, password change).
        """
        async with self.uow_factory() as uow:
            user = await uow.users.get(user_id)
        if user is None or not user.is_active or user.token_version != token_version:
            return None
        return user

    # ----------------------------------------------------------------- login
    async def authenticate(self, username: str, password: str) -> User:
        """Return the account if ``username`` / ``password`` are right.

        Raises InvalidCredentialsError otherwise. The time taken does not
        depend on whether the username exists (see passwords.verify_password).
        """
        async with self.uow_factory() as uow:
            user = await uow.users.get_by_username(normalize_username(username))

        valid, new_hash = await verify_password(password, user.password_hash if user else None)
        # The active flag is checked AFTER the hash, so that a deactivated
        # account answers exactly as slowly as an active one.
        if not valid or user is None or not user.is_active:
            raise InvalidCredentialsError
        if new_hash is not None:
            # Hash produced with weaker parameters than today's: upgraded
            # now, the only moment the clear password is available.
            async with self.uow_factory() as uow:
                uow.users.add(user)
                user.password_hash = new_hash
        return user

    async def change_password(self, user_id: uuid.UUID, current_password: str, new_password: str) -> User:
        """Change the caller's own password, after checking the current one.

        Asking for the current password means a session left open on a
        shared computer is not enough to take over the account. Returns the
        account, whose ``token_version`` was incremented: the caller must be
        given a new token (the old ones, everywhere, are now refused).
        """
        async with self.uow_factory() as uow:
            user = await uow.users.get(user_id)
        if user is None:
            raise UserNotFoundError
        valid, _ = await verify_password(current_password, user.password_hash)
        if not valid:
            raise WrongPasswordError
        new_hash = await hash_password(new_password)
        async with self.uow_factory() as uow:
            uow.users.add(user)
            user.password_hash = new_hash
            user.token_version += 1
        logger.info("Password changed for user %s (other sessions revoked).", user.username)
        return user

    # -------------------------------------------------------- administration
    async def list_users(self) -> list[User]:
        async with self.uow_factory() as uow:
            return await uow.users.list_all()

    async def create_user(self, username: str, display_name: str, password: str, role: Role) -> User:
        """Create an account (values already validated by the schema).

        The username is checked first for a clear answer, and the UNIQUE
        constraint still answers if two requests race for the same name.
        """
        async with self.uow_factory() as uow:
            taken = await uow.users.get_by_username(username) is not None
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
            async with self.uow_factory() as uow:
                uow.users.add(user)
                # created_at is filled by PostgreSQL (server default): read it back.
                await uow.users.reload(user)
        except UniqueViolationError as exc:
            if exc.involves(USERNAME_CONSTRAINT):
                raise UsernameTakenError from None
            raise
        logger.info("Account %s created with role %s.", username, role.value)
        return user

    async def update_user(self, actor_id: uuid.UUID, user_id: uuid.UUID, changes: UserChanges) -> User:
        """Apply an administrator's changes to an account."""
        if user_id == actor_id and (
            changes.is_active is False or (changes.role is not None and changes.role != Role.ADMIN)
        ):
            raise SelfLockoutError
        # Hash before the transaction (slow, see module docstring).
        new_hash = await hash_password(changes.password) if changes.password is not None else None

        async with self.uow_factory() as uow:
            user = await uow.users.get(user_id)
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
        async with self.uow_factory() as uow:
            if await uow.users.count_usable_admins() > 0:
                return "existing"
        if password is None:
            raise InitialAdminError(
                "No administrator can sign in yet. Set NUAGE_ADMIN_USERNAME and NUAGE_ADMIN_PASSWORD "
                "in .env (at least 12 characters), then restart the server."
            )
        password_hash = await hash_password(password)

        try:
            async with self.uow_factory() as uow:
                seed = await uow.users.get(seed_user_id)
                if seed is not None and seed.password_hash == LOCKED_PASSWORD_HASH:
                    seed.username = username
                    seed.display_name = display_name
                    seed.password_hash = password_hash
                    seed.role = Role.ADMIN.value
                    seed.is_active = True
                    seed.token_version += 1
                    outcome = "claimed"
                else:
                    uow.users.add(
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
        except UniqueViolationError as exc:
            if exc.involves(USERNAME_CONSTRAINT):
                raise InitialAdminError(
                    f"No administrator can sign in, and the username {username!r} (NUAGE_ADMIN_USERNAME) "
                    "is already used by another account. Choose another one in .env."
                ) from None
            raise
        return outcome
