# 0004. Keep file bytes on disk and their index in PostgreSQL

- Status: Accepted
- Date: 2026-11-12

## Context

The private cloud stores files of any size, up to several gigabytes. Users
see names, folders and sizes; the bytes must be streamed in and out without
filling the RAM (`/tmp` is a RAM disk on this server, shared with the model),
and no path on disk may ever be derived from user input.

## Decision

Store the bytes on the 2 TB data disk as `<storage>/<user_id>/<file_id>`
(server-generated UUIDs only), and their metadata (display name, type, size,
owner, folder) in the `files` table. Folders are **logical** (`folders`
table), never directories on disk. Uploads are the raw request body, streamed
to a `.part` file, `fsync`ed and atomically renamed; the row is inserted
**after** the bytes are safe, and the bytes are deleted again if the insert
fails (compensating action).

## Alternatives considered

| Option | Why not |
|---|---|
| Bytes in the database (`bytea`, large objects) | Huge dumps, slow backups, memory pressure on PostgreSQL |
| Real directories mirroring the user's folders | Disk paths built from user names (path traversal), renaming a folder = moving files |
| An object store (MinIO, S3 API) | One more service for a single machine; same "index in the database" problem anyway |
| Multipart upload (`UploadFile`) | Starlette spools each file to `/tmp`, i.e. RAM on this server |

## Consequences

- Constant memory whatever the file size; one write per upload.
- Path traversal is impossible by construction; renaming or moving is one `UPDATE`.
- The database and the disk cannot share a transaction: a crash between the
  write and the insert leaves an orphan file (invisible, only wasted space);
  a clean-up job is planned (v0.8).
- Backups must save both halves together (`scripts/backup.sh`).
- Details: [CLOUD_STORAGE.md](../CLOUD_STORAGE.md) §3 to §5.
