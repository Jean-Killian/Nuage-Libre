"""Pydantic schema of the health check answer."""

from typing import Literal

from pydantic import BaseModel


class HealthOut(BaseModel):
    ollama: Literal["up", "down"]
    database: Literal["up", "down"]
    ollama_version: str | None = None
    model: str
