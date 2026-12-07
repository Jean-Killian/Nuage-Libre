"""add authentication to users

Authentication and roles (v0.6). The ``users`` table gets the columns a
real account needs; the tables holding the data (conversations, files,
folders) do NOT change: they already reference ``users`` since v0.5.

- ``display_name``   name shown in the interface;
- ``password_hash``  Argon2id hash (PHC string), never the password;
- ``role``           'admin' or 'user' (CHECK), default 'user' (least privilege);
- ``is_active``      deactivated accounts cannot sign in, default true;
- ``token_version``  revocation counter of the session tokens, default 0.

Plus CHECK constraints: allowed roles, username format (lower case, same
rule as app/services/account_policy.py), non-empty display name and hash.

Why the generated script was rewritten by hand
-----------------------------------------------
``alembic revision --autogenerate`` produced
``add_column('users', Column('display_name', nullable=False))`` (same for
``password_hash``), and no CHECK constraint at all (autogenerate does not
detect them). The ADD COLUMN works on an empty test database but FAILS on
the real one, which holds the Ghost User: PostgreSQL cannot add a NOT NULL
column without a value for the existing rows. The safe sequence of
migration c3e9a1d4b7f2 is used again:

1. add the columns as NULLABLE (role, is_active and token_version have a
   server default, so existing rows get it at once);
2. backfill the existing accounts:
   - ``display_name`` = their username;
   - ``password_hash`` = "!" (LOCKED: not a valid hash, no password can
     match it, as in /etc/shadow). Nobody can sign in as the Ghost User;
   - the Ghost User becomes 'admin': it owns every piece of existing data,
     and at the next startup the initial administrator of .env CLAIMS this
     very row (same id, see UserService.ensure_initial_admin). All the
     conversations, files and folders are thus attached to the
     administrator without moving a single row: nothing can be lost;
3. switch the columns to NOT NULL and add the CHECK constraints.

No server default is kept on ``display_name`` and ``password_hash``: a new
account must always state them ("fail closed").

All of it runs in one transaction (PostgreSQL has transactional DDL).

Revision ID: a1f4c2e9b7d3
Revises: 6bb4819d7897
Create Date: 2026-11-13 14:39:22.375011
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1f4c2e9b7d3"
down_revision: str | None = "6bb4819d7897"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copies (a migration never imports application code, see c3e9a1d4b7f2):
# app.auth.GHOST_USER_ID and app.models.LOCKED_PASSWORD_HASH.
GHOST_USER_ID = uuid.UUID("a644871e-8417-4565-91f6-0813f368ff3c")
LOCKED_PASSWORD_HASH = "!"  # noqa: S105  (a "no password" marker, not a secret)


def upgrade() -> None:
    # --- 1. New columns (nullable first when there is no default) -----------
    op.add_column("users", sa.Column("display_name", sa.String(length=100), nullable=True))
    op.add_column("users", sa.Column("password_hash", sa.String(length=255), nullable=True))
    op.add_column(
        "users", sa.Column("role", sa.String(length=16), server_default=sa.text("'user'"), nullable=False)
    )
    op.add_column(
        "users", sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False)
    )
    op.add_column(
        "users", sa.Column("token_version", sa.Integer(), server_default=sa.text("0"), nullable=False)
    )

    # --- 2. Backfill the existing accounts (data migration) -----------------
    # Lightweight table description: only the columns used, so this script
    # does not depend on the current ORM models.
    users = sa.table(
        "users",
        sa.column("id", sa.UUID()),
        sa.column("username", sa.String()),
        sa.column("display_name", sa.String()),
        sa.column("password_hash", sa.String()),
        sa.column("role", sa.String()),
    )
    op.execute(users.update().values(display_name=users.c.username, password_hash=LOCKED_PASSWORD_HASH))
    op.execute(users.update().where(users.c.id == GHOST_USER_ID).values(role="admin"))

    # --- 3. NOT NULL + integrity rules --------------------------------------
    op.alter_column("users", "display_name", existing_type=sa.String(length=100), nullable=False)
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=False)
    op.create_check_constraint("ck_users_role", "users", "role IN ('admin', 'user')")
    op.create_check_constraint(
        "ck_users_username_format", "users", "username ~ '^[a-z0-9][a-z0-9._-]{2,49}$'"
    )
    op.create_check_constraint("ck_users_display_name_not_empty", "users", "display_name <> ''")
    op.create_check_constraint("ck_users_password_hash_not_empty", "users", "password_hash <> ''")


def downgrade() -> None:
    # Information lost on downgrade: passwords, roles, deactivations and
    # display names. The data itself (conversations, files, folders) stays
    # attached to the same account ids, so v0.5 still finds it.
    op.drop_constraint("ck_users_password_hash_not_empty", "users", type_="check")
    op.drop_constraint("ck_users_display_name_not_empty", "users", type_="check")
    op.drop_constraint("ck_users_username_format", "users", type_="check")
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_column("users", "token_version")
    op.drop_column("users", "is_active")
    op.drop_column("users", "role")
    op.drop_column("users", "password_hash")
    op.drop_column("users", "display_name")
