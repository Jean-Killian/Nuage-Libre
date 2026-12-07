"""Adapters to systems outside the application (ports & adapters).

A feature module describes what it needs from the outside world as a port
(an interface, e.g. ``app.modules.chat.ports.ChatModel``); an adapter
implements it for one concrete technology (here: Ollama). Replacing the
technology means writing another adapter; the module does not change.
"""
