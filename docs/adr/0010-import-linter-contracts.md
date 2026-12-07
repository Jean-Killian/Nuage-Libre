# 0010. Check the architecture rules automatically with import-linter

- Status: Accepted
- Date: 2026-12-07

## Context

The rules of ADRs 0007 and 0008 (the core knows no module, services import
neither FastAPI nor SQLAlchemy, modules use each other's public API only,
dependencies go one way) are only useful if they stay true. Written in a
document, they erode silently: one convenient import in a hurry, and the
boundary is gone without anyone noticing, exactly how `FolderService` came to
use `FileRepository` before v0.7.

## Decision

Add **import-linter** (development dependency, static analysis of the
imports, nothing sent anywhere) with 9 contracts in `pyproject.toml`, and
run `uv run lint-imports` in the final check of every change, next to the
tests and Ruff (AGENTS.md rule 9, CI in v0.12):

1. `app.core` imports no module, adapter, nor `app.main`;
2. only `app.main` knows the whole application;
3. services, ports, policies and errors import neither `fastapi`,
   `starlette`, `httpx` nor `sqlalchemy` (direct imports; an ORM model
   loading SQLAlchemy indirectly is accepted, see ADR 0008);
4. modules reach an adapter only through their `deps.py`;
5. and 6. other modules use only the public API of `users` and `folders`;
7. `health` uses only the AI engine port of `chat`;
8. and 9. one-way dependencies between modules (no cycle).

This is an *architecture fitness function* (Ford, Parsons, Kua, *Building
Evolutionary Architectures*): an automated test of an architectural
property.

## Alternatives considered

| Option | Why not |
|---|---|
| Rules in documentation only | Not enforced; erodes |
| Code review only | One developer: nobody else reviews |
| Hand-written pytest checking imports with `ast` | Reinvents import-linter, less readable contracts |
| PyTestArch / Tach | Similar; import-linter is the most widely used, mature and declarative (TOML) |

## Consequences

- Breaking a boundary fails the check with the exact file and line (checked
  on purpose: an `import sqlalchemy` added to `folders/service.py` and a
  files → users repository import were both caught).
- A new module must be added to contracts 5 to 9 when it gets a public API
  or new dependencies: the contracts document the intended dependency graph.
- One more development tool (pure Python, local).
