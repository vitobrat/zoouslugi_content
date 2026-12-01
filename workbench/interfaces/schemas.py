"""Strict command envelopes accepted by the HTTP adapter."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Command(BaseModel):
    """Idempotency key supplied by the UI before the first send."""

    model_config = ConfigDict(extra="forbid")
    id: UUID


class Brief(Command):
    """New work in one selected format."""

    mode: Literal["carousel", "video"]
    text: str = Field(min_length=1, max_length=32000)


class WithNote(Command):
    """Additional direction attached to a production command."""

    note: str = Field(default="", max_length=32000)


class Commission(WithNote):
    """Freeze the idea revision reviewed by the user."""

    expected_revision: int | None = Field(default=None, ge=1)


class Turn(Command):
    """One user message, including a message buffered during generation."""

    text: str = Field(min_length=1, max_length=32000)


class Edit(BaseModel):
    """The complete current editorial draft."""

    model_config = ConfigDict(extra="forbid")
    title: str
    description: str
    steps: list[str]


class Metadata(BaseModel):
    """User-editable creative metadata, independent of material versions."""

    model_config = ConfigDict(extra="forbid", strict=True)
    title: str | None = None
    favorite: bool | None = None
