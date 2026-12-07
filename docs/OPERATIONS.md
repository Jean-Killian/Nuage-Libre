# Operations: environment, backup and restore

How to set up the development environment, and how to save and restore the
data of a running Nuage Libre. Introduced in v0.6.1.

## 1. Development environment (uv)

Nuage Libre uses [uv](https://docs.astral.sh/uv/) for everything Python:
the interpreter, the virtual environment and the dependencies. Why this tool
rather than `pip` + `requirements.txt`: [ADR 0006](adr/0006-uv-for-dependencies.md).

| File | Role | Edited by |
|---|---|---|
| `pyproject.toml` | Direct dependencies with their minimum compatible version (`>=`), dev tools in `[dependency-groups] dev`, tool configuration | hand, or `uv add` |
| `uv.lock` | Exact version **and SHA-256 checksum** of every package, direct and transitive | `uv lock` / `uv add` only, never by hand |
| `.python-version` | Python version used for development (`3.15`) | hand |
| `.venv/` | The virtual environment, rebuilt from `uv.lock` (git-ignored) | `uv sync` only |

```bash
uv sync                       # create or update .venv exactly as uv.lock describes
uv sync --no-dev              # runtime only: what the future container installs
uv run pytest -q              # run a tool inside .venv, without "activating" it
uv add <package>              # new runtime dependency (pyproject.toml + uv.lock)
uv add --dev <package>        # new development tool
uv lock --upgrade             # move everything to the latest compatible versions
uv tree                       # who depends on what (--invert --package X: who needs X)
```

`uv sync` also **removes** any package that is not in `uv.lock`: the
environment cannot drift. Before v0.6.1, the old `venv/` contained about thirty
packages nobody had declared (among them `sentry-sdk`, `fastapi-cloud-cli` and
OpenTelemetry *exporters*, i.e. libraries made to send data to remote
services), installed by hand at some point; none was used by the code, and
`uv sync` left them out.

> `opentelemetry-api` is still installed: FastAPI 0.165 depends on it. Only
> the *API* package is present, which does nothing unless an SDK and an
> exporter are configured; neither is installed, so no telemetry can leave the
> machine (rule 3 of `AGENTS.md`).

## 2. Backup

```bash
scripts/backup.sh                                # into ~/Backups/nuage_libre/<date>/
NUAGE_BACKUP_DIR=/some/where scripts/backup.sh   # elsewhere
```

**When:** before every `alembic upgrade` on the real database, before any
risky manual operation, and regularly until v0.12 automates it.

**What a backup contains** (`<backup dir>/<YYYY-MM-DD_HHMMSS>/`):

| Item | Content | Why this way |
|---|---|---|
| `nuage_libre.dump` | `pg_dump --format=custom` of the real database | Compressed, consistent (one transaction, even while the app runs), restorable whole or table by table with `pg_restore` |
| `storage/` | Copy of `NUAGE_STORAGE_DIR` made with `rsync --link-dest` | Unchanged files are **hard links** to the previous backup: every backup folder is complete on its own, but only what changed takes new space (measured: 23 MB for the first backup, 200 KB for the next one) |
| `SHA256SUMS` | Checksum of the dump | Detects a copy corrupted later (`sha256sum -c SHA256SUMS`) |

**The two halves belong together.** The database says which files exist and
who owns them; the storage folder holds their bytes under UUID names. A
database restored without its files points to missing bytes; files without the
database are anonymous. The script saves both in the same folder.

**Security of the backups.** They contain password hashes and every user's
files: the script sets `umask 077` (owner-only permissions). They are not
encrypted yet (v0.12: restic).

**Where.** The default folder is on the system disk (`/var/home`, NVMe
1 TB), a different physical disk from the data (`/var/mnt/Lexar2To`, NVMe
2 TB): one failed disk cannot take both copies. A copy outside the machine
(fire, theft, ransomware) is planned for v0.12.

## 3. Restore

A backup that has never been restored is a hope, not a backup. This
procedure was executed on 2026-12-07 (see §4).

### 3.1 Check the backup

```bash
cd ~/Backups/nuage_libre/<date>
sha256sum -c SHA256SUMS                                          # "nuage_libre.dump: OK"
podman exec -i nuage-postgres pg_restore --list < nuage_libre.dump | head
```

### 3.2 Replace the real data

Stop the application first (nobody must write during the restore), and take
a fresh backup of the current state, in case the restore is the mistake.

```bash
scripts/backup.sh                           # safety copy of the current state

# 1. Database: recreate it empty, owned by nuage_owner, then load the dump.
podman exec nuage-postgres dropdb   -U postgres nuage_libre
podman exec nuage-postgres createdb -U postgres -O nuage_owner nuage_libre
podman exec nuage-postgres psql -U postgres -d nuage_libre -c "REVOKE ALL ON DATABASE nuage_libre FROM PUBLIC; GRANT CONNECT ON DATABASE nuage_libre TO nuage_app;"
podman exec -i nuage-postgres pg_restore -U postgres --exit-on-error -d nuage_libre < ~/Backups/nuage_libre/<date>/nuage_libre.dump

# 2. Files: make the storage folder identical to the backup.
#    --delete removes the files uploaded after the backup, whose rows no
#    longer exist in the restored database.
rsync -a --delete ~/Backups/nuage_libre/<date>/storage/ <NUAGE_STORAGE_DIR>/

# 3. Check the schema version, then start the application.
uv run alembic current
```

Why `createdb` + `pg_restore` rather than `pg_restore --create`: the
database-level privileges (`REVOKE … FROM PUBLIC`, `GRANT CONNECT`) are set by
`db/init/01-create-roles.sh`, not stored in the dump; recreating the database
by hand applies them again. Table privileges (`nuage_app` limited to
`SELECT/INSERT/UPDATE/DELETE`) are in the dump and come back with it.

## 4. Restore test (2026-12-07)

The backup was restored into a temporary database
(`nuage_libre_restore_check`), compared with the real one, then dropped:

| Table | Real database | Restored copy |
|---|---|---|
| users | 1 | 1 |
| conversations | 23 | 23 |
| messages | 80 | 80 |
| folders | 11 | 11 |
| files | 68 | 68 |
| alembic_version | `a1f4c2e9b7d3` | `a1f4c2e9b7d3` |

The `storage/` copy held the 68 files referenced by the `files` table.
Commands used:

```bash
podman exec nuage-postgres createdb -U postgres -O nuage_owner nuage_libre_restore_check
podman exec -i nuage-postgres pg_restore -U postgres --exit-on-error -d nuage_libre_restore_check < nuage_libre.dump
# row counts compared on both databases with psql, then:
podman exec nuage-postgres dropdb -U postgres nuage_libre_restore_check
```

Repeat this test after every change to the backup script, and at least once
before the defense.
