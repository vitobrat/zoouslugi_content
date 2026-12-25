"""Strict command envelopes accepted by the HTTP adapter."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from workbench.domain.model import MAX_CREATIVES, MAX_IDEAS, CodexSelection


class Command(BaseModel):
    """Idempotency key supplied by the UI before the first send."""

    model_config = ConfigDict(extra="forbid")
    id: UUID


class Brief(Command):
    """New work in one selected format."""

    mode: Literal["carousel", "video"]
    idea_count: int = Field(default=MAX_IDEAS, ge=1, le=MAX_IDEAS, strict=True)
    plan_styles: bool = False
    model: str | None = None
    thinking: str | None = None
    text: str = Field(min_length=1, max_length=32000)

    def selection(self) -> CodexSelection | None:
        """Preserve the original command shape for pre-selector clients."""
        if self.model is None and self.thinking is None:
            return None
        return CodexSelection(self.model or "", self.thinking or "")


class WithNote(Command):
    """Additional direction attached to a production command."""

    note: str = Field(default="", max_length=32000)


class Revision(WithNote):
    """Apply the note to the draft the user reviewed."""

    expected_revision: int | None = Field(default=None, ge=1, strict=True)


class Commission(WithNote):
    """Freeze the idea revision reviewed by the user."""

    expected_revision: int | None = Field(default=None, ge=1)
    creative_count: int = Field(default=MAX_CREATIVES, ge=1, le=MAX_CREATIVES, strict=True)


class Turn(Command):
    """One user message, including a message buffered during generation."""

    text: str = Field(min_length=1, max_length=32000)
    expected_version_id: UUID | None = None


class Edit(BaseModel):
    """The complete current editorial draft."""

    model_config = ConfigDict(extra="forbid")
    expected_revision: int | None = Field(default=None, ge=1, strict=True)
    title: str
    description: str
    steps: list[str]


class Metadata(BaseModel):
    """User-editable creative metadata, independent of material versions."""

    model_config = ConfigDict(extra="forbid", strict=True)
    title: str | None = None
    favorite: bool | None = None
