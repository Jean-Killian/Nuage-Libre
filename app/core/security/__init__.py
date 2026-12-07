"""Security building blocks that do not depend on any feature module.

- ``passwords``  Argon2id hashing and constant-time verification
- ``tokens``     signed session tokens (JWT HS256) and the cookie name
- ``csrf``       middleware refusing cross-origin state-changing requests

Who the caller is (``get_current_user``) is the users module's job
(``app/modules/users/current_user.py``): it needs the ``users`` table.
"""
