# Changelog

All notable changes to Nuage Libre, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
the roadmap of the [README](README.md#roadmap): a minor version (`0.x`) per
milestone, a patch version (`0.x.y`) for smaller steps in between. Each
version links to the commit or document that explains it in detail.

## [0.7.0] - 2026-12-07

Feature-based modular architecture. A refactoring: **no change in behaviour**
for users and no change to the database schema. Every route keeps its
status codes, messages and headers; the 215 existing tests pass unchanged
(only their imports were updated).

### Changed
- The backend is organised by feature: `app/modules/{users,folders,files,chat,health}`,
  each with its router, schemas, service, rules, errors, ports, repository,
  models and dependency wiring; a shared foundation in `app/core/`
  (settings, database and unit of work, domain errors, security); the Ollama
  client in `app/adapters/ollama/`; `app/main.py` is the composition root
  ([ADR 0007](docs/adr/0007-feature-modules.md)). Files were moved with
  `git mv`, so their history is kept.
- Services depend on ports (`typing.Protocol`): they receive a factory of
  **units of work** (one short transaction each) instead of a SQLAlchemy
  session, and never import FastAPI, SQLAlchemy or httpx; SQL errors are
  translated into `PersistenceError` / `UniqueViolationError`
  ([ADR 0008](docs/adr/0008-ports-adapters-unit-of-work.md)).
- Expected failures are **domain errors** carrying their HTTP status,
  answered by one handler; 22 hand-written `except XxxError: raise
  HTTPException(...)` blocks of the routers are gone ([ADR 0009](docs/adr/0009-domain-errors-translated-once.md)).
- `OllamaError` is now `AIEngineError` (chat module), and `ChatChunk` /
  `ModelInfo` belong to the chat module's port.
- The cloud summary (`GET /api/files/summary`) is computed by the files
  module (it was in the folders service, which made folders depend on files).
- Saved conversations are read and deleted through a new
  `ConversationService` (the router used the repository directly).
- The message length limit (413) is checked by the chat service, not the
  router.
- The values of the initial administrator in `.env` are checked at startup
  (`app/modules/users/bootstrap.py`) instead of when the settings are
  loaded: same rules and messages, and the core no longer depends on the
  users module.
- Message ids are generated in Python (`uuid4`), like conversation ids.
- The database engine is created on first use (`get_engine()`), not at import.
- Tests moved to `tests/core/`, `tests/adapters/`, `tests/modules/<module>/`.
- Mentions of RAG in the interface and the docs now point to v0.9 (roadmap
  of v0.6.1).

### Added
- import-linter with 9 architecture contracts in `pyproject.toml`
  (`uv run lint-imports`), part of the final check
  ([ADR 0010](docs/adr/0010-import-linter-contracts.md)).
- 18 tests: `FolderService` (8) and `ChatService` / `ConversationService` (6)
  alone, with in-memory fakes of their ports (no database, no GPU), and the
  core (4): error handler, unit of work, error translation. 233 tests in total.
- ADRs 0007 to 0010; `docs/ARCHITECTURE.md` §2 rewritten (modules, ports,
  unit of work, rules between modules).

### Not in this version
- The front-end split into ES modules per feature: planned for v0.7.1.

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
