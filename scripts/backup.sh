#!/usr/bin/env bash
# =============================================================================
# Nuage Libre - manual backup of the database AND the stored files.
#
#   scripts/backup.sh                 back up into $NUAGE_BACKUP_DIR
#                                     (default: ~/Backups/nuage_libre)
#
# Run it before every migration and before any risky operation. Restore
# procedure and the reasons behind each choice: docs/OPERATIONS.md.
#
# A cloud keeps its data in TWO places that must be saved together:
#   - PostgreSQL: accounts, conversations, and the index of files and folders;
#   - the storage folder (NUAGE_STORAGE_DIR): the bytes of the files.
# A database without the bytes points to missing files; bytes without the
# database are anonymous blobs named by UUID. Both are saved in one
# timestamped folder, so a restore always takes a matching pair.
#
# Each run creates <backup dir>/<YYYY-MM-DD_HHMMSS>/ with:
#   nuage_libre.dump   pg_dump "custom" format (compressed, restorable
#                      table by table with pg_restore)
#   storage/           copy of the storage folder; unchanged files are hard
#                      links to the previous backup (rsync --link-dest), so a
#                      new backup only costs the space of what changed, yet
#                      every folder is a complete, independent copy
#   SHA256SUMS         checksums of the dump, to detect a corrupted copy
#
# Known limits (addressed in v0.12 with restic, see the roadmap): manual,
# not encrypted, no automatic rotation. The default folder is on the system
# disk, a different physical disk from the data (2 TB NVMe), so the failure
# of one disk does not take both copies.
# =============================================================================
set -euo pipefail

cd "$(dirname "$0")/.."   # the repository root, wherever the script is called from

CONTAINER="nuage-postgres"
DATABASE="nuage_libre"
BACKUP_ROOT="${NUAGE_BACKUP_DIR:-$HOME/Backups/nuage_libre}"
STAMP="$(date +%Y-%m-%d_%H%M%S)"
TARGET="$BACKUP_ROOT/$STAMP"

# The storage folder is read from the application's own settings
# (app/core/config.py): one source of truth, the same value the server uses.
STORAGE_DIR="$(uv run --quiet python -c 'from app.config import get_settings; print(get_settings().storage_dir)')"

# umask 077: everything created below is readable by the owner only. The
# backup contains password hashes and every user's files.
umask 077
mkdir -p "$TARGET"

echo "Backing up into $TARGET"

# --- 1. Database ------------------------------------------------------------
# pg_dump runs INSIDE the container, as the "postgres" superuser over the
# container's local socket: no password to handle, nothing exposed. The dump
# is a consistent snapshot (one transaction), even if the app keeps running.
# --format=custom: compressed, and pg_restore can restore all or part of it.
echo "  1/3 database $DATABASE (pg_dump)"
podman exec "$CONTAINER" pg_dump --username=postgres --format=custom "$DATABASE" > "$TARGET/$DATABASE.dump"

# A dump that pg_restore cannot read is no backup: list its table of
# contents now rather than discover the problem on the day of the restore.
podman exec -i "$CONTAINER" pg_restore --list < "$TARGET/$DATABASE.dump" > /dev/null

# --- 2. Stored files ----------------------------------------------------------
# The latest previous backup, if any, serves as the base for hard links.
PREVIOUS="$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d ! -name "$STAMP" | sort | tail -n 1)"
echo "  2/3 storage folder $STORAGE_DIR (rsync)"
if [[ -d "$STORAGE_DIR" ]]; then
    LINK_DEST=()
    if [[ -n "$PREVIOUS" && -d "$PREVIOUS/storage" ]]; then
        LINK_DEST=(--link-dest="$PREVIOUS/storage")
    fi
    # -a keeps permissions and dates; the trailing "/" copies the CONTENT
    # of the folder into storage/.
    rsync -a "${LINK_DEST[@]}" "$STORAGE_DIR/" "$TARGET/storage/"
else
    echo "      (no storage folder yet: nothing has been uploaded)"
fi

# --- 3. Checksums -------------------------------------------------------------
echo "  3/3 checksums"
(cd "$TARGET" && sha256sum "$DATABASE.dump" > SHA256SUMS)

echo "Done: $(du -sh "$TARGET" | cut -f1) in $TARGET"
