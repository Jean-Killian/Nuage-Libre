"""Files module: the private cloud (upload, list, summary, download).

Public API: none needed by other modules yet. The RAG module (v0.9) will
use the file service to read the files a user adds to the AI memory.

Inside the module: ``router.py`` (/api/files), ``service.py``,
``ports.py``, ``repository.py`` (index in PostgreSQL), ``storage.py``
(bytes on disk), ``models.py``, ``schemas.py``, ``policy.py``,
``errors.py``, ``deps.py``.
"""
