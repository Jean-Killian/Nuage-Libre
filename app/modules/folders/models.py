"""Table of the folders module.

    users 1 ──────< N folders 1 ──────< N folders (sub-folders)
                          1 ──────< N files

    - a user owns 0..N folders; a folder sits in 0..1 parent folder of the
      SAME user (none = at the root of the cloud) and contains 0..N
      sub-folders and 0..N files. Folders are purely logical: see Folder.

The files themselves belong to the files module (``app/modules/files``),
whose table points to this one. Full data model: docs/DATABASE.md.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Folder(Base):
    """A folder of the private cloud: a purely LOGICAL container.

    Folders exist only in this table. On disk, every file stays at
    "<user_id>/<file_id>" whatever folder it is shown in (see StoredFile),
    which means:

    - a folder name is never part of a path on disk: no path traversal, no
      characters forbidden by the file system, no length limit of the disk;
    - renaming or moving a folder (future) is one UPDATE of one row, not a
      move of gigabytes on the disk;
    - the security of the storage folder does not change at all.

    The tree is an *adjacency list*: each folder points to its parent
    (``parent_id``), NULL meaning "at the root of the cloud". It is the
    simplest model to keep consistent (one row per folder, nothing to update
    elsewhere when a folder is added), and PostgreSQL walks it with a
    recursive query (WITH RECURSIVE) to build the path of a folder.
    """

    __tablename__ = "folders"

    # Generated in Python (uuid4) by the repository, like files: the object
    # is then complete without being reloaded after the INSERT.
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    # Folders are only metadata (no bytes on disk), so deleting a user can
    # safely delete them with CASCADE, like conversations. Files keep their
    # own ON DELETE RESTRICT, which still protects the user's bytes.
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE", name="fk_folders_user_id_users"),
        nullable=False,
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Display name (cleaned, see app/modules/folders/policy.py: clean_folder_name).
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # (id, user_id) is unique anyway since id is the primary key. Declaring
        # it lets the composite foreign keys below reference the PAIR.
        UniqueConstraint("id", "user_id", name="uq_folders_id_user_id"),
        # Composite foreign key: the parent must be a folder of the SAME
        # user. With a plain "parent_id REFERENCES folders(id)", a buggy or
        # malicious request could hang a folder under someone else's tree;
        # here PostgreSQL itself refuses it, whatever the application does.
        # ON DELETE CASCADE: deleting a folder deletes its sub-folders, but
        # the files they contain stop it (files: ON DELETE RESTRICT), so
        # bytes on disk are never forgotten.
        ForeignKeyConstraint(
            ["parent_id", "user_id"],
            ["folders.id", "folders.user_id"],
            ondelete="CASCADE",
            name="fk_folders_parent_id_folders",
        ),
        # Two folders side by side cannot share a name (like any file
        # system), so a path such as "Courses / 2026" is never ambiguous.
        # NULLS NOT DISTINCT (PostgreSQL 15+): by default NULL values are all
        # "different", so two "Photos" folders at the ROOT (parent_id NULL)
        # would both be accepted. This option treats the root as one place.
        # The constraint's index also answers "sub-folders of X, by name".
        UniqueConstraint(
            "user_id",
            "parent_id",
            "name",
            name="uq_folders_user_id_parent_id_name",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint("name <> ''", name="ck_folders_name_not_empty"),
        # A folder cannot be its own parent (the smallest possible cycle).
        # Longer cycles cannot be created through the API (a folder only
        # gets a parent that already exists, and there is no "move" yet);
        # the recursive path query is bounded anyway (MAX_FOLDER_DEPTH).
        CheckConstraint("parent_id <> id", name="ck_folders_not_own_parent"),
    )
