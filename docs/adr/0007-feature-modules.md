# 0007. Organise the backend by feature (modular monolith)

- Status: Accepted
- Date: 2026-12-07

## Context

Until v0.6 the backend was organised by technical layer: `app/routers/`,
`app/services/`, `app/repositories/`, one `models.py` and one `schemas.py`
for everything. It was a sound start (v0.2), but with five features it
showed its limits:

- one feature was spread over five folders (folders: `routers/folders.py`,
  `services/folder_service.py`, `repositories/folder_repository.py`, part of
  `models.py`, part of `schemas.py`, part of `services/file_policy.py`);
- nothing stopped one feature from reaching into another one's internals:
  `FolderService` used `FileRepository` to compute the cloud summary, and the
  conversations router queried the repository directly, skipping the service;
- `config.py` imported the account rules (`account_policy.py`): the
  infrastructure depended on a feature;
- the roadmap adds three large features (RAG, file types, agent): each would
  have grown every layer folder further.

## Decision

Organise `app/` as a **modular monolith**: one deployable application, one
database, but one package per feature in `app/modules/` (`users`, `folders`,
`files`, `chat`, `health`), each containing all its layers with the same
file names (`router.py`, `schemas.py`, `service.py`, `policy.py`,
`errors.py`, `ports.py`, `repository.py`, `models.py`, `deps.py`).

- `app/core/` holds what every module needs and knows no feature
  (settings, database engine and unit of work, domain errors, security
  primitives); `app/adapters/` holds implementations of ports that talk to
  outside systems (Ollama).
- A module's `__init__.py` is its **public API**; other modules import only
  from there. Dependencies go one way: users ← folders ← files,
  users ← chat ← health.
- Tables reference each other by name (`ForeignKey("users.id")`), so no
  module imports another one's ORM classes.
- `app/main.py` is the composition root: the only file that knows every
  module.

The move was done with `git mv` (history kept), with **no change of
behaviour**: the 215 existing tests passed unchanged (imports aside).

## Alternatives considered

| Option | Why not |
|---|---|
| Keep the layered folders | Fine for 2 features, not for 8; nothing enforces the boundaries between features |
| Microservices (one service per feature) | Network calls, distributed transactions, several deployments for one person on one server: complexity with no benefit at this scale |
| Full Domain-Driven Design (aggregates, domain events, separate domain model) | Too much ceremony for the size of the domain; the useful parts (bounded modules, ubiquitous language, explicit rules) are kept |

## Consequences

- A change to a feature touches one folder; a new feature (RAG, v0.9) is a new
  module using the others through their public API.
- The boundaries are checked, not just described (ADR 0010).
- Two cycles had to be broken: the cloud summary moved from folders to
  files, and the name hygiene shared by files and folders moved to
  `app/core/text.py`.
- The validation of the initial administrator of `.env` moved from
  `config.py` (at settings load) to `users/bootstrap.py` (at startup): same
  rules, same message, checked a moment later.
- More files (65 Python files in `app/` instead of 34), each smaller and with one role.
- The front-end (`static/js/`) is not split yet: ES modules per feature are
  planned for v0.7.1.
