"""Chat module: talk with the local AI models, and the saved conversations.

Public API (what other modules may import):

- ``app.modules.chat.ports``: ``ChatModel`` (the AI engine port) and the
  objects it exchanges (``ChatChunk``, ``ModelInfo``);
- ``app.modules.chat.errors.AIEngineError``: how an engine reports failures;
- ``app.modules.chat.deps.get_chat_model``: the AI engine in use (the
  health module asks it for its version).

Why this file imports nothing: the Ollama adapter (``app/adapters/ollama``)
imports the chat ports, and ``deps.py`` imports the adapter. If this
``__init__`` imported ``deps``, importing the adapter first would run
adapter -> chat/__init__ -> deps -> adapter (half-loaded) -> ImportError:
an import cycle. The public names are therefore imported from their own
files, listed above.

Inside the module: ``router_chat.py`` (/api/chat),
``router_conversations.py`` (/api/conversations), ``router_models.py``
(/api/models), ``service.py``, ``catalog.py``, ``ports.py``,
``repository.py``, ``models.py``, ``schemas.py``, ``errors.py``,
``deps.py``.
"""
