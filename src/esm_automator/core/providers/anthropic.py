"""
Anthropic provider implementation.

Handles communication with Anthropic's API for the application.
"""

from __future__ import annotations

import importlib
import os
from functools import cache
from typing import TYPE_CHECKING, Unpack, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    import anthropic
    from anthropic.types import Message
    from pydantic import BaseModel

from src.esm_automator.core.config import read_app_settings
from src.esm_automator.core.models import StructuredGenerationUnsupportedError
from src.esm_automator.core.providers.base import (
    LLMProvider,
    ProviderArgs,
)


@cache
def get_anthropic_client(api_key: str, base_url: str | None) -> anthropic.Anthropic:
    anthropic_mod = importlib.import_module("anthropic")
    return cast(
        "anthropic.Anthropic",
        anthropic_mod.Anthropic(api_key=api_key, base_url=base_url),
    )


class AnthropicProvider(LLMProvider):
    __slots__ = ("async_client", "client", "model_name", "temperature")

    def __init__(self, **kwargs: Unpack[ProviderArgs]) -> None:
        api_key_value = kwargs.get("api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key_value:
            raise ValueError(
                "Execution failed: Missing ANTHROPIC_API_KEY value in environment."
            )

        base_url_value = kwargs.get("base_url")

        anthropic_mod = importlib.import_module("anthropic")

        self.client = get_anthropic_client(
            api_key=api_key_value, base_url=base_url_value
        )
        self.async_client = anthropic_mod.AsyncAnthropic(
            api_key=api_key_value, base_url=base_url_value
        )
        self.model_name = kwargs.get("model_name", "claude-sonnet-5")
        self.temperature = kwargs.get("temperature", 0.0)

    def __repr__(self) -> str:
        return f"AnthropicProvider(model_name={self.model_name!r})"

    def __str__(self) -> str:
        return f"Anthropic Provider Engine [Active Model: {self.model_name}]"

    def _call_api_sync(
        self, _prompt: str, _system_instruction: str, _response_schema: type[BaseModel]
    ) -> BaseModel:
        raise StructuredGenerationUnsupportedError(
            "Anthropic does not support native Pydantic structured output directly. "
            "Falling back to JSON mode."
        )

    async def _call_api_async(
        self, _prompt: str, _system_instruction: str, _response_schema: type[BaseModel]
    ) -> BaseModel:
        raise StructuredGenerationUnsupportedError(
            "Anthropic does not support native Pydantic structured output directly. "
            "Falling back to JSON mode."
        )

    def _extract_text(self, response: Message) -> str:
        if not response.content:
            raise ValueError(
                "Unexpected response format from Anthropic API: empty content."
            )

        text_blocks = []
        for block in response.content:
            if hasattr(block, "type") and block.type == "text":
                text_blocks.append(str(block.text))
            elif isinstance(block, dict) and block.get("type") == "text":
                text_blocks.append(str(block.get("text", "")))

        if text_blocks:
            return "".join(text_blocks)

        raise ValueError(
            "Unexpected response format from Anthropic API: no text blocks found."
        )

    def _call_api_fallback_sync(self, prompt: str, system_instruction: str) -> str:
        response = self.client.messages.create(
            model=self.model_name,
            max_tokens=4096,
            system=system_instruction,
            messages=[{"role": "user", "content": prompt}],
        )
        return self._extract_text(response)

    async def _call_api_fallback_async(
        self, prompt: str, system_instruction: str
    ) -> str:
        response = await self.async_client.messages.create(
            model=self.model_name,
            max_tokens=4096,
            system=system_instruction,
            messages=[{"role": "user", "content": prompt}],
        )
        return self._extract_text(response)

    async def fetch_available_models(self) -> Sequence[str]:
        response = await self.async_client.models.list()
        return [model.id for model in response.data]

    def filter_candidate_models(self, candidate_models: Sequence[str]) -> Sequence[str]:
        app_settings = read_app_settings()
        validation_settings = app_settings.get("validation", {})
        invalid_keywords = validation_settings.get("invalid_model_keywords", [])

        return [
            model
            for model in candidate_models
            if not any(keyword in model for keyword in invalid_keywords)
        ]

    @property
    def supports_temperature(self) -> bool:
        return False
