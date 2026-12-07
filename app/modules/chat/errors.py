"""Domain errors of the chat module (HTTP status from app/core/errors.py).

``AIEngineError`` is also part of the contract with the AI engine adapter
(``app/adapters/ollama``): an adapter reports every failure of the engine
with it, with a message safe to show the user. It was ``OllamaError``
until v0.7; the chat module now names the failure by what it means, not by
the product that causes it.
"""

from app.core.errors import InvalidInputError, NotFoundError, ServiceUnavailableError, TooLargeError


class ConversationNotFoundError(NotFoundError):
    """The conversation does not exist OR belongs to another user."""

    def __init__(self) -> None:
        super().__init__("Conversation not found.")


class UnknownModelError(InvalidInputError):
    """The requested model is not installed or cannot be used for chat (422)."""

    def __init__(self, name: str) -> None:
        super().__init__("This model is not installed.")
        self.name = name


class MessageTooLongError(TooLargeError):
    """The message is longer than NUAGE_MAX_MESSAGE_LENGTH (413)."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"Message too long (max {limit} characters).")
        self.limit = limit


class AIEngineError(ServiceUnavailableError):
    """Any failure talking to the AI engine, with a message safe to show (503).

    Before the stream starts (checking the model list), it becomes an HTTP
    503 answer; during the stream, an ``{"type": "error"}`` event.
    """
