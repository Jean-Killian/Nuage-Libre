# 0003. Use PostgreSQL with pgvector as the single database

- Status: Accepted
- Date: 2026-11-09

## Context

The application stores accounts, conversations, and the index of files and
folders, accessed concurrently by several devices. The RAG feature (roadmap
v0.9) will also store document embeddings and search them by similarity.
The data must be protected even if the application is compromised.

## Decision

Use **PostgreSQL 18** in a Podman container (image `pgvector/pgvector:pg18`),
bound to `127.0.0.1`, with three roles: `postgres` (administration only),
`nuage_owner` (schema, used by Alembic) and `nuage_app` (rows only, used by
the application). Schema changes go through **Alembic** migrations.

## Alternatives considered

| Option | Why not |
|---|---|
| SQLite | One writer at a time, no roles or privileges, no vector search comparable to pgvector |
| MySQL / MariaDB | No equivalent of pgvector in the same maturity; fewer integrity features used here (`UNIQUE NULLS NOT DISTINCT`, recursive CTEs, rich CHECKs) |
| A separate vector database (Qdrant, Chroma) for RAG | One more service to run, secure and back up; relational and vector data could not be joined or saved together |

## Consequences

- Integrity is enforced by the database itself (foreign keys, composite keys,
  CHECK constraints), not only by Python code.
- A compromised application cannot drop or alter tables (`nuage_app` rights).
- One backup (`pg_dump`) covers relational and, later, vector data.
- A server process to run and maintain, unlike SQLite.
- Details: [ARCHITECTURE.md](../ARCHITECTURE.md) §4.6, [DATABASE.md](../DATABASE.md).
