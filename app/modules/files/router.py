"""HTTP routes of the private cloud (presentation layer).

    POST /api/files?folder_id=...    upload one file (into a folder) -> 201 Created
    GET  /api/files?folder_id=...    the files of a folder, newest first
    GET  /api/files/summary          totals over the whole cloud
    GET  /api/files/{id}/download    download it (or view it with ?inline=true)

``folder_id`` is optional: absent means the root of the cloud. Folders
themselves are managed by the folders module (app/modules/folders/router.py).

Errors are domain errors raised by the service (``errors.py``) and turned
into HTTP answers by the single handler of ``app/core/error_handlers.py``.
The except blocks left are protocol-level: an undecodable X-File-Name
header, and the client disconnecting mid-upload (a Starlette exception,
which the service cannot know about).

Upload protocol: the request body IS the file
----------------------------------------------
The usual FastAPI approach (``UploadFile``, multipart/form-data) was
measured as a poor fit for this server: Starlette first copies every
uploaded file into a temporary file under /tmp, and on Bazzite /tmp is a
*tmpfs*, i.e. RAM (16 GB, shared with the LLM). A 4 GB video would occupy
4 GB of RAM, then be copied a second time to the data disk.

Instead, like Amazon S3 (PutObject) or Google Drive (uploadType=media), the
client sends the raw bytes of the file as the body:

    POST /api/files
    Content-Type: application/octet-stream
    Content-Length: 182734
    X-File-Name: Rapport%20de%20stage.pdf      (percent-encoded UTF-8)

    <the bytes of the file>

The router hands ``request.stream()`` to the service, which writes each
chunk straight to its final disk, as it arrives: constant memory whatever
the file size, one single write, and the size limit can be enforced
before the first byte is read (Content-Length).

Side benefit, CSRF protection by construction: a page from another
website can only send "simple" cross-origin requests without the
browser's permission (CORS preflight), and a simple request cannot carry a
custom header such as X-File-Name nor the application/octet-stream type.
A multipart/form-data upload, on the contrary, is a simple request that
any website could submit on the user's behalf.
"""

import uuid
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from starlette.requests import ClientDisconnect

from app.modules.files.deps import get_file_service
from app.modules.files.errors import IncompleteUploadError
from app.modules.files.schemas import CloudSummaryOut, FileOut
from app.modules.files.service import FileService
from app.modules.users import get_current_user_id

router = APIRouter(prefix="/api/files", tags=["files"])

# Sent with every downloaded or viewed file except PDF, audio and video
# (see file_policy.needs_sandbox). "sandbox" turns the response into an isolated,
# script-less origin; default-src 'none' forbids loading anything else.
# style-src 'unsafe-inline' is needed by the browser's own image viewer
# page (it centres the picture with inline styles), and img/media-src
# 'self' let the browser display the image or play the media itself.
SANDBOX_POLICY = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; sandbox"


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=FileOut,
    summary="Upload a file to the private cloud",
    # The body is read by hand (request.stream()), so FastAPI cannot infer
    # its schema: it is described here for the /docs page, where it shows
    # a file picker.
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "The raw bytes of the file (not multipart/form-data).",
            "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
    responses={
        400: {"description": "Upload interrupted before the end of the file"},
        404: {"description": "Destination folder not found (or owned by another user)"},
        411: {"description": "Content-Length header missing (e.g. chunked transfer)"},
        413: {"description": "File larger than NUAGE_MAX_UPLOAD_BYTES"},
        415: {"description": "Body is not application/octet-stream"},
        422: {"description": "X-File-Name missing, not percent-encoded UTF-8, or empty"},
        500: {"description": "The database could not index the file (nothing is kept)"},
        507: {"description": "Not enough free space left on the server's disk"},
    },
)
async def upload_file(
    request: Request,
    response: Response,
    x_file_name: str = Header(
        alias="X-File-Name",
        min_length=1,
        max_length=4096,
        description="Name of the file, percent-encoded UTF-8 (JavaScript: encodeURIComponent(file.name)).",
    ),
    folder_id: uuid.UUID | None = Query(default=None, description="Destination folder; absent = the root."),
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: FileService = Depends(get_file_service),
) -> FileOut:
    """Store the request body as a new file of the caller's cloud.

    Uploading only STORES the file. Adding it to the AI memory (RAG) will
    be a separate, explicit action (``is_vectorized`` stays false).
    """
    # --- 1. Protocol checks: nothing of the body has been read yet ---------
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/octet-stream":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Send the raw bytes of the file with 'Content-Type: application/octet-stream'.",
        )
    content_length = request.headers.get("content-length")
    if content_length is None:
        # Without it the size is unknown until the end: refuse rather than
        # discover too late that the file does not fit.
        raise HTTPException(
            status_code=status.HTTP_411_LENGTH_REQUIRED, detail="The Content-Length header is required."
        )
    if not (content_length.isascii() and content_length.isdigit()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Content-Length header.")
    try:
        # HTTP headers are ASCII: the name travels percent-encoded.
        # errors="strict": malformed UTF-8 is an error, not silently replaced.
        raw_filename = unquote(x_file_name, encoding="utf-8", errors="strict")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="X-File-Name must be the percent-encoded UTF-8 name of the file.",
        ) from None

    # --- 2. Business rules and storage (service layer) ---------------------
    # Every business error (invalid name 422, unknown folder 404, too large
    # 413, disk full 507, truncated body 400, not indexed 500) is a domain
    # error answered by app/core/error_handlers.py.
    try:
        stored = await service.upload(
            user_id,
            raw_filename,
            request.stream(),
            declared_size=int(content_length),
            folder_id=folder_id,
        )
    except ClientDisconnect:
        # The client vanished mid-upload: same answer as a truncated body.
        raise IncompleteUploadError() from None

    # REST: a 201 Created response points to the new resource.
    response.headers["Location"] = f"/api/files/{stored.id}/download"
    return stored


@router.get(
    "",
    response_model=list[FileOut],
    responses={404: {"description": "Folder not found (or owned by another user)"}},
)
async def list_files(
    folder_id: uuid.UUID | None = Query(default=None, description="Folder to list; absent = the root."),
    limit: int = Query(default=200, ge=1, le=1000),
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: FileService = Depends(get_file_service),
):
    """The caller's files in one folder, newest first (``file_path`` is never exposed)."""
    return await service.list_files(user_id, folder_id, limit)


@router.get("/summary", response_model=CloudSummaryOut)
async def cloud_summary(
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: FileService = Depends(get_file_service),
):
    """Number of files and folders, total size and files in the AI memory,
    over the WHOLE cloud of the caller (the file list only shows one folder)."""
    return await service.summary(user_id)


@router.get(
    "/{file_id}/download",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/octet-stream": {}}, "description": "The bytes of the file"},
        404: {"description": "File not found (or owned by another user)"},
    },
)
async def download_file(
    # Typed as a UUID: "../../etc/passwd" or any other non-UUID value is
    # rejected with 422 by FastAPI before this function even runs.
    file_id: uuid.UUID,
    inline: bool = Query(
        default=False, description="Display in the browser instead of downloading (safe types only)."
    ),
    user_id: uuid.UUID = Depends(get_current_user_id),
    service: FileService = Depends(get_file_service),
) -> FileResponse:
    """Send one of the caller's files.

    ``?inline=true`` asks to VIEW the file; it is honoured only for types
    the browser can display without running scripts (images, PDF, audio,
    video, text shown as plain text). Anything else, HTML and SVG
    included, is always sent as a download.
    """
    plan = await service.plan_download(user_id, file_id, inline=inline)

    headers = {
        # Never guess the type from the content: a text file that looks
        # like HTML stays text, an "image" that contains a script stays an
        # (invalid) image.
        "X-Content-Type-Options": "nosniff",
        # Other websites cannot embed our files (<img src="http://nuage/...">).
        "Cross-Origin-Resource-Policy": "same-origin",
        # Links clicked inside a viewed PDF do not reveal the file's URL.
        "Referrer-Policy": "no-referrer",
        # Personal data: the browser must not keep a copy in its disk cache.
        "Cache-Control": "no-store",
    }
    if plan.sandbox:
        headers["Content-Security-Policy"] = SANDBOX_POLICY

    # FileResponse streams the file from disk in chunks (constant memory),
    # supports Range requests (seeking in a video) and builds a
    # Content-Disposition header that encodes non-ASCII names (RFC 6266 /
    # RFC 5987: filename*=utf-8''...).
    return FileResponse(
        plan.path,
        media_type=plan.media_type,
        filename=plan.filename,
        content_disposition_type="inline" if plan.inline else "attachment",
        headers=headers,
    )
