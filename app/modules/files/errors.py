"""Domain errors of the files module (HTTP status from app/core/errors.py).

Until v0.7 the router mapped each of these to a status code and a message
by hand (six except blocks for the upload route alone); each error now
carries both, and the single handler of ``app/core/error_handlers.py``
answers.
"""

from app.core.errors import (
    BadRequestError,
    InsufficientStorageError,
    NotFoundError,
    ServerError,
    TooLargeError,
)
from app.modules.files.policy import human_size


class CloudFileNotFoundError(NotFoundError):
    """No such file for this user (it does not exist OR belongs to someone else)."""

    def __init__(self) -> None:
        super().__init__("File not found.")


class UploadTooLargeError(TooLargeError):
    """The file is larger than NUAGE_MAX_UPLOAD_BYTES (413)."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"File too large: the limit is {human_size(limit)}.")
        self.limit = limit


class NotEnoughDiskSpaceError(InsufficientStorageError):
    """Accepting the file would leave less than NUAGE_MIN_FREE_DISK_BYTES free (507)."""

    def __init__(self) -> None:
        super().__init__("Not enough free space on the server's disk.")


class IncompleteUploadError(BadRequestError):
    """The body ended before the announced number of bytes was received,
    or the client disconnected (400). The client is usually gone already;
    answering 400 mainly keeps the logs clean (one line, no stack trace)."""

    def __init__(self) -> None:
        super().__init__("Upload interrupted before the end of the file.")


class UploadNotSavedError(ServerError):
    """The bytes were received but the database refused or failed to index
    them (500); nothing is kept. The cause is only written to the logs."""

    def __init__(self) -> None:
        super().__init__("The file was received but could not be saved. Please try again.")
