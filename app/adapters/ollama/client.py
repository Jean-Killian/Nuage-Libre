"""Client for the local Ollama inference server: an ADAPTER of the chat port.

This module is the only place that knows Ollama's HTTP protocol. It
implements the ``ChatModel`` port of the chat module
(``app/modules/chat/ports.py``): the rest of the application works with
simple Python objects (``ChatChunk``, ``ModelInfo``) and a single exception
type (``AIEngineError``, answered 503). If we later switch engine (e.g. to
llama.cpp server or vLLM), a new adapter is written next to this one and
``app/modules/chat/deps.py`` picks it: nothing else changes.

The dependency points INTO the business code (the adapter imports the
port, never the reverse): this is the Dependency Inversion Principle.

Ollama streaming protocol (``POST /api/chat`` with ``"stream": true``):
the response is NDJSON, i.e. one JSON object per line, for example:

    {"message": {"role": "assistant", "thinking": "The user asks..."}, "done": false}
    {"message": {"role": "assistant", "content": "Hello"}, "done": false}
    {"message": {"role": "assistant", "content": "!"}, "done": false}
    {"done": true, "eval_count": 42, "total_duration": 1234567890, ...}

Durations are given in nanoseconds.
"""

import json
from collections.abc import AsyncIterator

import httpx

from app.modules.chat.errors import AIEngineError
from app.modules.chat.ports import ChatChunk, ModelInfo


class OllamaClient:
    """Implements ``app.modules.chat.ports.ChatModel`` over Ollama's HTTP API."""

    def __init__(self, base_url: str, read_timeout: float = 300.0) -> None:
        self.base_url = base_url.rstrip("/")
        # connect: fail fast (5 s) if Ollama is not running.
        # read: a big model can take a while before the first token
        #       (loading weights into VRAM), so we are more patient here.
        self.timeout = httpx.Timeout(connect=5.0, read=read_timeout, write=30.0, pool=5.0)

    async def version(self) -> str:
        """Return the Ollama version; raises AIEngineError if unreachable."""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                response = await client.get(f"{self.base_url}/api/version")
                response.raise_for_status()
                return response.json().get("version", "unknown")
        except httpx.HTTPError as exc:
            raise AIEngineError(f"Ollama unreachable at {self.base_url}") from exc

    async def list_models(self) -> list[ModelInfo]:
        """Return every model installed in Ollama.

        Recent Ollama versions include ``capabilities`` in this listing. If an
        older version omits it, we assume a plain chat model ("completion").
        """
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AIEngineError(f"Cannot list models from Ollama at {self.base_url}") from exc

        models = []
        for item in data.get("models", []):
            details = item.get("details") or {}
            models.append(
                ModelInfo(
                    name=item["name"],
                    size_bytes=item.get("size", 0),
                    family=details.get("family"),
                    parameter_size=details.get("parameter_size"),
                    quantization=details.get("quantization_level"),
                    capabilities=tuple(item.get("capabilities") or ("completion",)),
                )
            )
        return models

    async def stream_chat(
        self, model: str, messages: list[dict[str, str]], num_ctx: int
    ) -> AsyncIterator[ChatChunk]:
        """Send the conversation to the model and yield the answer piece by piece.

        ``messages`` is the list of ``{"role": ..., "content": ...}`` dicts in
        chronological order. The model has no memory of its own: the full
        context must be sent with every request.
        """
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            # num_ctx sets the context window, and therefore the VRAM
            # reserved for the KV cache. It is set explicitly to keep memory
            # usage predictable and avoid out-of-memory crashes.
            "options": {"num_ctx": num_ctx},
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as response:
                    if response.status_code != 200:
                        # Ollama answers errors as {"error": "..."},
                        # e.g. 404 "model 'xyz' not found".
                        body = (await response.aread()).decode(errors="ignore")
                        try:
                            detail = json.loads(body).get("error", body)
                        except json.JSONDecodeError:
                            detail = body
                        raise AIEngineError(f"Ollama error ({response.status_code}): {detail}")

                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue  # ignore a malformed line rather than abort
                        # Errors can also happen mid-stream (e.g. GPU OOM).
                        if "error" in data:
                            raise AIEngineError(f"Ollama error: {data['error']}")

                        message = data.get("message", {})
                        if data.get("done"):
                            total_ns = data.get("total_duration")
                            yield ChatChunk(
                                content=message.get("content", ""),
                                done=True,
                                token_count=data.get("eval_count"),
                                total_ms=total_ns // 1_000_000 if total_ns else None,
                            )
                            return
                        yield ChatChunk(
                            thinking=message.get("thinking", ""),
                            content=message.get("content", ""),
                        )
        except httpx.ConnectError as exc:
            raise AIEngineError(f"Cannot reach Ollama at {self.base_url}. Is the container running?") from exc
        except httpx.TimeoutException as exc:
            raise AIEngineError("Ollama took too long to answer (timeout).") from exc
        except httpx.HTTPError as exc:
            raise AIEngineError(f"Connection to Ollama failed: {exc}") from exc
        # The stream ended without a final "done" message: the server crashed
        # or the connection was cut. Report it instead of silently truncating.
        raise AIEngineError("Ollama closed the stream before the answer was complete.")
