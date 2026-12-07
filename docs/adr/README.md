# Architecture Decision Records (ADR)

An ADR is a short document that records **one** architecture decision: the
situation that forced a choice, the choice, the options that were rejected
and what the decision costs. The format comes from Michael Nygard
(*Documenting Architecture Decisions*, 2011) and is used by many teams
(GitHub, the UK Government Digital Service, Spotify...).

Why keep them, when `docs/ARCHITECTURE.md` already explains the design:

- `ARCHITECTURE.md` describes the system **as it is today**; ADRs record
  **why it became so, at the time**. When a decision is replaced, its ADR is
  not edited but marked *Superseded by ADR-00XX*: the history stays readable.
- One file per decision is quick to read before changing something, and to
  quote ("see ADR 0005") in a code review or in front of a jury.

## Rules

- File name: `NNNN-short-title.md`, numbered in order, never renumbered.
- Status: *Proposed*, *Accepted*, *Deprecated* or *Superseded by NNNN*.
- An accepted ADR is not rewritten; a new decision gets a new ADR.
- Short: one page. The long explanation stays in the other `docs/` files,
  which the ADR links to.

## Template

```markdown
# NNNN. Title in the imperative ("Use X for Y")

- Status: Accepted
- Date: YYYY-MM-DD

## Context
The situation and the forces at play: needs, constraints, what hurts.

## Decision
What we do, in one or two sentences, then the details that matter.

## Alternatives considered
| Option | Why not |
|---|---|

## Consequences
What becomes easier, what becomes harder, what we accept to lose.
```

## Index

| # | Decision | Status | Date |
|---|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted | 2026-12-07 |
| [0002](0002-fastapi-async-backend.md) | Use FastAPI with an async stack end to end | Accepted | 2026-11-05 |
| [0003](0003-postgresql-with-pgvector.md) | Use PostgreSQL with pgvector as the single database | Accepted | 2026-11-09 |
| [0004](0004-files-on-disk-index-in-database.md) | Keep file bytes on disk and their index in PostgreSQL | Accepted | 2026-11-12 |
| [0005](0005-jwt-in-httponly-cookie.md) | Authenticate with a JWT in an HttpOnly cookie, checked against the database | Accepted | 2026-11-13 |
| [0006](0006-uv-for-dependencies.md) | Manage Python and dependencies with uv and a lock file | Accepted | 2026-12-07 |
| [0007](0007-feature-modules.md) | Organise the backend by feature (modular monolith) | Accepted | 2026-12-07 |
| [0008](0008-ports-adapters-unit-of-work.md) | Make services depend on ports, with a Unit of Work per transaction | Accepted | 2026-12-07 |
| [0009](0009-domain-errors-translated-once.md) | Raise domain errors in services, translate them to HTTP once | Accepted | 2026-12-07 |
| [0010](0010-import-linter-contracts.md) | Check the architecture rules automatically with import-linter | Accepted | 2026-12-07 |

Earlier decisions not yet written as ADRs are explained in
[ARCHITECTURE.md](../ARCHITECTURE.md) §4 (NDJSON streaming, UUID keys,
vendored front-end libraries, design tokens...).
