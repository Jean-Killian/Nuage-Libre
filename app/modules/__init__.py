"""Feature modules: one package per feature of the application (v0.7).

Each module holds everything about its feature, in layers:

    router*.py     presentation: HTTP only (validation, status codes)
    schemas.py     DTOs: what goes in and out of the API (Pydantic)
    service.py     business logic; depends only on ports
    ports.py       interfaces (typing.Protocol) the service needs
    repository.py  adapter: SQL through SQLAlchemy, + the module's unit of work
    models.py      the module's tables (ORM)
    errors.py      the module's domain errors (subclasses of app.core.errors)
    policy.py      pure business rules (no I/O)
    deps.py        dependency injection: builds the service for FastAPI

``__init__.py`` of each module is its PUBLIC API: another module may only
import what it exports, never its repository or its tables. See
docs/ARCHITECTURE.md §2 and docs/adr/0007-feature-modules.md.
"""
