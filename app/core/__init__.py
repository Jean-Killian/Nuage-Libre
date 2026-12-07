"""The shared kernel: what every feature module needs, and nothing more.

- ``config``    typed settings read from the environment / .env
- ``db``        engine, sessions, the Unit of Work base class, SQL helpers
- ``errors``    domain errors and their single translation into HTTP
- ``security``  password hashing, session tokens, the CSRF (Origin) check
- ``text``      cleaning of names typed by users

Rule (checked by import-linter, see pyproject.toml): ``app.core`` never
imports a feature module (``app.modules``) nor an adapter (``app.adapters``).
The dependencies only go one way: the modules use the core, not the
reverse. That is what keeps the core small and stable while modules come
and go (docs/adr/0007-feature-modules.md).
"""
