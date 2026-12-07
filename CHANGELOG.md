# Changelog

All notable changes to Nuage Libre, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
the roadmap of the [README](README.md#roadmap): a minor version (`0.x`) per
milestone, a patch version (`0.x.y`) for smaller steps in between. Each
version links to the commit or document that explains it in detail.

## [0.6.1] - 2026-12-07

Foundations before the v0.7 refactoring. No change in behaviour for users.

### Changed
- Dependencies are managed by **uv**: declared in `pyproject.toml`
  (runtime + `dev` group), locked with versions and hashes in `uv.lock`,
  Python pinned to 3.15 by `.python-version`; one `.venv`, commands run with
  `uv run` ([ADR 0006](docs/adr/0006-uv-for-dependencies.md)).
- Locking moved dependencies to their latest compatible versions, among them
  FastAPI 0.165.2, Uvicorn 0.55.0, httpx 0.29.0, SQLAlchemy 2.1.10, pwdlib 0.4.2
  (same Argon2id parameters: `m=65536, t=3, p=4`), Ruff 0.17.6.
- Roadmap rewritten (README): feature-based architecture (v0.7), file manager
  (v0.8), RAG (v0.9), AI agent and opt-in web search (v0.10), multimodal
  (v0.11, optional), industrialisation (v0.12), accessibility, PWA and GDPR
  (v0.13), v1.0.
- `AGENTS.md`: new rule 5 (dependencies through `uv add` only), backup before
  any migration of the real database (rule 4).

### Added
- `scripts/backup.sh`: database dump (`pg_dump`, custom format, checked with
  `pg_restore --list`) and incremental copy of the stored files (`rsync
  --link-dest`), with checksums, in one timestamped folder.
- `docs/OPERATIONS.md`: development environment, backup, restore procedure
  and the result of a real restore test.
- `docs/adr/`: Architecture Decision Records (template, index, ADRs 0001 to 0006).
- This changelog.

### Removed
- `requirements.txt` and `requirements-dev.txt` (replaced by `pyproject.toml`
  and `uv.lock`).
- About thirty undeclared packages of the old environment (`sentry-sdk`,
  `fastapi-cloud-cli`, OpenTelemetry exporters...), none used by the code.

## [0.6.0] - 2026-12-07 (developed 2026-11-13)

Accounts: sign-in (JWT in an `HttpOnly` cookie, Argon2id), roles admin /
member, account management, login screen; the Ghost User's data handed over to
the first administrator. Commit `7de2435`; design in
[ARCHITECTURE.md](docs/ARCHITECTURE.md) §4.17.

## [0.5.1] - 2026-11-13

Folders, whole-folder upload, chat that follows the answer, softer glows,
revalidated static files. Commit `c81b653`.

## [0.5.0] - 2026-11-12

Private cloud (streamed upload, `files` table, split-screen workspace) and
multi-user foundation (Ghost User). Commit `fc5bb71`.

## [0.4.0] - 2026-11-09

Visual identity: mascot, cloud bubbles, three themes, no CDN; LaTeX rendering
(0.4.1). Commit `b1c8224`.

## [0.2.0 - 0.3.0] - 2026-11-09

Layered architecture, PostgreSQL persistence, Alembic migrations, tests,
model selector, Markdown rendering. Commit `f14e2e1`.

## [0.1.0] - 2026-11-05

Minimal chat with Ollama, streamed answers. Commit `91a3c09`.
