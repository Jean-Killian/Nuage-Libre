"""Table of the users module: the accounts.

    users: the accounts (v0.6: login with an Argon2id password, a role
    "admin" or "user", deactivation). Every other table hangs off it:
    conversations, folders and files have a ``user_id`` foreign key to
    ``users.id``, declared by THEIR module with the table name only
    (``ForeignKey("users.id")``): this module does not know them.

The complete data model (MCD / MLD) is in docs/DATABASE.md. The
authoritative schema is the Alembic migrations (``migrations/versions/``);
these classes must stay in sync with them.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Role(StrEnum):
    """What an account is allowed to do (RBAC, Role-Based Access Control).

    - ``admin``: everything a user can do, plus managing the accounts
      (create, list, deactivate). An administrator does NOT see the other
      users' conversations or files: data isolation applies to everyone.
    - ``user``: their own conversations and files only.

    A StrEnum: each member IS its string ("admin" == Role.ADMIN), so it is
    stored as plain text and the CHECK constraint below can list the values.
    """

    ADMIN = "admin"
    USER = "user"


# Value of ``password_hash`` for an account that cannot sign in. "!" is the
# convention of /etc/shadow for a locked account: it is not a valid hash of
# anything, so no password can ever match it. The Ghost User of v0.5 got it
# from migration a1f4c2e9b7d3, until it is claimed by the initial
# administrator (app/modules/users/service.py).
LOCKED_PASSWORD_HASH = "!"  # noqa: S105  (a "no password" marker, not a secret)


class User(Base):
    """A person who can sign in to Nuage Libre and owns data in it.

    The table existed before authentication (v0.5, one "Ghost User" row) so
    that ``conversations.user_id`` and ``files.user_id`` were real foreign
    keys from day one. Authentication (v0.6) only ADDED columns here; the
    tables that hold the data did not change at all.
    """

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    # Login name, always lower case (see policy.py). The
    # UNIQUE constraint below is backed by a B-tree index, which also serves
    # the login query "WHERE username = ?": no separate index is needed.
    username: Mapped[str] = mapped_column(String(50), nullable=False)
    # Name shown in the interface ("Killian"); free text, cleaned.
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Argon2id hash in the PHC string format, e.g.
    # "$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>": the algorithm, its
    # cost parameters and the random salt travel WITH the hash, so the
    # parameters can be raised later without breaking existing accounts.
    # The password itself is never stored, anywhere.
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # Least privilege by default: an account is a plain user unless the
    # administrator explicitly says otherwise.
    role: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'user'"))
    # Deactivating an account (instead of deleting it) keeps its data and
    # signs it out at once: every request re-reads this column.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # Revocation counter for the session tokens. Each token carries the
    # value it was issued with; changing the password or deactivating the
    # account adds 1, and every older token is refused from that moment
    # (a JWT cannot be "deleted" on the server otherwise). See current_user.py.
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # Two accounts can never share a login name (enforced by the
        # database itself, whatever the application code does).
        UniqueConstraint("username", name="uq_users_username"),
        # Same values as the Role enum: a row inserted by hand, or by buggy
        # code, cannot invent a role such as "superadmin".
        CheckConstraint("role IN ('admin', 'user')", name="ck_users_role"),
        # Same pattern as account_policy.USERNAME_PATTERN, so even a direct
        # SQL INSERT cannot create "Killian" next to "killian".
        CheckConstraint("username ~ '^[a-z0-9][a-z0-9._-]{2,49}$'", name="ck_users_username_format"),
        CheckConstraint("display_name <> ''", name="ck_users_display_name_not_empty"),
        CheckConstraint("password_hash <> ''", name="ck_users_password_hash_not_empty"),
    )
