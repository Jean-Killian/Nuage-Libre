# 0008. Make services depend on ports, with a Unit of Work per transaction

- Status: Accepted
- Date: 2026-12-07

## Context

In v0.6 every service method received the request's SQLAlchemy
`AsyncSession`, created its repositories by hand and opened its
transactions itself (`async with session.begin()`). `ChatService` received
an `OllamaClient` and an `async_sessionmaker`. Consequences:

- the business code depended on SQLAlchemy and on Ollama's client: it could
  only be tested through the HTTP API with a real database;
- failure paths that are hard to provoke for real (PostgreSQL refusing the
  COMMIT after a successful generation, two requests racing for a folder
  name) were untested or tested by patching internals;
- `SQLAlchemyError` was caught in the services: the business layer knew the
  ORM's exception classes.

## Decision

Apply the **Dependency Inversion Principle** (the "D" of SOLID) with a light
**hexagonal architecture** (ports and adapters, Alistair Cockburn):

- each module declares in `ports.py`, with `typing.Protocol`, what its
  service needs: a repository, a **unit of work** (`async with` = one
  transaction), and for chat a `ChatModel` (the AI engine);
- adapters fulfil them: `Sql<Module>UnitOfWork` and `Sql<X>Repository`
  (SQLAlchemy), `FileStorage` (disk), `OllamaClient` (HTTP); `deps.py`
  chooses them;
- a service receives a **factory** of units of work and opens one short unit
  per step (Martin Fowler's *Unit of Work*): COMMIT if the block ends
  normally, ROLLBACK if it raises; slow work (Argon2, streaming, the model)
  always happens between units of work, never inside one;
- `SqlUnitOfWork` translates SQLAlchemy errors into `PersistenceError` /
  `UniqueViolationError`, so services never import SQLAlchemy.

"Light": ORM models are still the objects the services handle and return.
There is no separate domain model mapped by hand.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep passing `AsyncSession` to services | Services tied to SQLAlchemy, untestable without PostgreSQL |
| Full hexagonal with pure domain entities | Every model written twice plus mappers, for no gain at this size; can be adopted per module later if a domain grows |
| Abstract base classes (`abc.ABC`) for ports | Forces adapters to inherit; `Protocol` (structural typing) lets `FolderService` fit the files module's `FolderLookup` port as it is |
| A dependency-injection container library | `Depends()` and plain constructors are enough; one library less (rule: local and minimal) |

## Consequences

- Services are unit-tested with in-memory fakes: 14 tests, no database, no
  GPU (`tests/modules/*/test_service.py`), including the two hard failure
  paths above.
- Replacing Ollama means writing one adapter and changing one line of
  `chat/deps.py`.
- Message ids are generated in Python (`uuid4`), like conversation ids, so
  the service knows the id of the answer without flushing a session.
- More indirection to read: a reader must know that `uow.folders` is a
  `SqlFolderRepository` in production (documented in each `deps.py`).
