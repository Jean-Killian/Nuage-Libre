"""Table of the files module: the index of the private cloud.

    users 1 ──────< N files
    - a user owns 0..N files stored in the private cloud. A user who still
      owns files cannot be deleted (ON DELETE RESTRICT): see StoredFile.
    - a file is shown in 0..1 folder of the same user (none = the root).

The foreign keys name the tables only (``users``, ``folders``): this module
does not import the classes of the users and folders modules. Full data
model: docs/DATABASE.md.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class StoredFile(Base):
    """One file uploaded to the private cloud.

    The row is the *index card* of the file; the bytes themselves live on
    disk, under the storage folder (NUAGE_STORAGE_DIR), at ``file_path``.
    See docs/CLOUD_STORAGE.md for the full life cycle and security model.
    """

    __tablename__ = "files"

    # Generated in Python (uuid4) by the service BEFORE the insert, because
    # the id is also the name of the file on disk, which is written first.
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    # ON DELETE RESTRICT (not CASCADE, unlike conversations): a row here is a
    # pointer to a physical file. PostgreSQL cannot delete files on disk, so
    # a cascade would silently "forget" files that still take up space. The
    # database therefore refuses to delete a user who still owns files; a
    # future account-deletion service must delete the bytes first (v0.6 only
    # DEACTIVATES accounts, which keeps their files).
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT", name="fk_files_user_id_users"),
        nullable=False,
    )
    # Folder the file is shown in; NULL = at the root of the cloud. Only
    # metadata: it does not change where the bytes are stored on disk.
    folder_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    # Display name chosen by the user (cleaned, see app/modules/files/policy.py).
    # It is NEVER used to build a path on disk.
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # Location of the bytes RELATIVE to the storage folder, always
    # "<user_id>/<file_id>" (two server-generated UUIDs). Relative, so the
    # storage folder can be moved by changing one setting, and so a value
    # in the database can never designate an arbitrary file of the server.
    file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    # Determined by the server from the file extension, never taken from
    # the client. 255 = RFC 6838 limit (127 for the type + 127 for the subtype).
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    # BIGINT: a 32-bit INTEGER would overflow at 2 GiB.
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # RAG preparation: False = stored in the cloud only; True (RAG, v0.9) = its
    # text has been split into chunks and embedded into pgvector, so the AI
    # can use it as context. Integration is a manual, explicit action.
    is_vectorized: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        # Two rows can never point to the same bytes: deleting one file
        # must never destroy the content of another.
        UniqueConstraint("file_path", name="uq_files_file_path"),
        # Defence in depth against path traversal, at the database level:
        # even a row inserted by hand cannot hold an absolute path or "..".
        # (left()/strpos() rather than LIKE '%..%': no "%" to escape in DDL.)
        CheckConstraint(
            "left(file_path, 1) <> '/' AND strpos(file_path, '..') = 0", name="ck_files_path_relative"
        ),
        CheckConstraint("size >= 0", name="ck_files_size_not_negative"),
        CheckConstraint("filename <> ''", name="ck_files_filename_not_empty"),
        # The folder must belong to the file's owner (composite foreign key,
        # same reasoning as fk_folders_parent_id_folders). ON DELETE
        # RESTRICT: a folder that still holds files cannot be deleted,
        # because its rows point to bytes PostgreSQL cannot delete.
        ForeignKeyConstraint(
            ["folder_id", "user_id"],
            ["folders.id", "folders.user_id"],
            ondelete="RESTRICT",
            name="fk_files_folder_id_folders",
        ),
        # The file manager lists "the files of user X in folder Y, newest
        # first". This index answers it directly. It replaces the former
        # (user_id, created_at) index: user_id still comes first, so it also
        # serves the foreign key checks when a user or a folder is deleted.
        Index("ix_files_user_id_folder_id_created_at", "user_id", "folder_id", "created_at"),
    )
