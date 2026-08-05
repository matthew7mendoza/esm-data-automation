"""
Data structures for the frontend.

Defines the types and classes used to pass data between UI components.
"""

from __future__ import annotations

from typing import Protocol, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from src.esm_automator.core.models import (
    ConfigState,
)


class TemplateMetadata(BaseModel):
    model_config = ConfigDict(frozen=True)
    description: str = Field(default="")
    author: str = Field(default="")
    is_custom: bool = Field(default=False)


__all__ = [
    "ConfigState",
    "TemplateMetadata",
    "UploadedFileProtocol",
]


class UploadedFileProtocol(Protocol):
    name: str
    type: str

    def getvalue(self) -> bytes: ...


class GenerationArgsPayload(TypedDict):
    target_document: str
    chosen_engine: str
    uploaded_files: list[UploadedFileProtocol]
    custom_name: str


class AuditArgsPayload(TypedDict):
    task_id: str
    chosen_engine: str
    answers: dict[str, str]
    source_context: str
