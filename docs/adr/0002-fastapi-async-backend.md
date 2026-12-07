# 0002. Use FastAPI with an async stack end to end

- Status: Accepted
- Date: 2026-11-05

## Context

The main workload is waiting: a language model takes from a few seconds to
several minutes to answer, while the server only relays tokens. Uploads of
several gigabytes are also long, mostly waiting for the network and the disk.
The server is one machine whose RAM is shared with the model, so one thread or
process per waiting request does not scale.

## Decision

Use **FastAPI** on **Uvicorn** (ASGI), and keep every I/O call asynchronous:
`httpx.AsyncClient` for Ollama, SQLAlchemy 2 async with `asyncpg` for
PostgreSQL, streamed request bodies for uploads. CPU-heavy work (Argon2id
hashing) runs in a worker thread so it never blocks the event loop.

## Alternatives considered

| Option | Why not |
|---|---|
| Flask | Synchronous by default: each waiting request holds a worker thread |
| Django (+ DRF) | Heavy for an API + one page; async support partial (ORM mostly synchronous) |
| Node.js (Express, Fastify) | Good at async, but the AI ecosystem the project needs next (RAG, embeddings, document parsing) is in Python |

## Consequences

- One process serves many slow requests at once (chat streams, uploads, lists).
- Validation (Pydantic) and the OpenAPI documentation at `/docs` come for free.
- Every library on the request path must be async; one blocking call freezes
  every user. Ruff's `ASYNC` rules catch the common mistakes.
- Details: [ARCHITECTURE.md](../ARCHITECTURE.md) §4.1 and §4.2.
