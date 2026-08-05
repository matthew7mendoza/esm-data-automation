"""
OpenAI provider implementation.

Handles communication with OpenAI's API for the application.
"""

from __future__ import annotations

import asyncio
import importlib
import os
from functools import cache
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    import openai
    from openai.types.chat import ChatCompletionMessageParam, ParsedChatCompletion
    from pydantic import BaseModel

from src.esm_automator.core.config import read_app_settings
from src.esm_automator.core.models import StructuredGenerationUnsupportedError
from src.esm_automator.core.providers.base import (
    LLMProvider,
)


@cache
def get_openai_client(api_key: str, base_url: str | None) -> openai.OpenAI:
    openai_mod = importlib.import_module("openai")
    return cast("openai.OpenAI", openai_mod.OpenAI(api_key=api_key, base_url=base_url))


class OpenAIProvider(LLMProvider):
    __slots__ = ("async_client", "client", "model_name", "temperature")

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_name: str = "gpt-4o",
        base_url: str | None = None,
        temperature: float = 0.0,
    ) -> None:
        api_key_value = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not api_key_value:
            raise ValueError(
                "Execution failed: Missing OPENAI_API_KEY value in environment."
            )

        openai = importlib.import_module("openai")

        self.client = get_openai_client(api_key=api_key_value, base_url=base_url)
        self.async_client = openai.AsyncOpenAI(api_key=api_key_value, base_url=base_url)
        self.model_name = model_name
        self.temperature = temperature

    def __repr__(self) -> str:
        return f"OpenAIProvider(model_name={self.model_name!r})"

    def __str__(self) -> str:
        return f"OpenAI Provider Engine [Active Model: {self.model_name}]"

    def _build_message_payload(
        self, system_instruction_text: str, user_prompt_text: str
    ) -> Sequence[ChatCompletionMessageParam]:
        return [
            {"role": "system", "content": system_instruction_text},
            {"role": "user", "content": user_prompt_text},
        ]

    def _extract_parsed_response(
        self,
        response_object: ParsedChatCompletion[BaseModel],
    ) -> BaseModel:
        parsed_response_data = response_object.choices[0].message.parsed
        if parsed_response_data is None:
            raise ValueError(
                "Failed to parse structured JSON response from OpenAI engine."
            )
        return parsed_response_data

    def _call_api_sync(
        self, prompt: str, system_instruction: str, response_schema: type[BaseModel]
    ) -> BaseModel:
        openai = importlib.import_module("openai")

        try:
            payload = self._build_message_payload(system_instruction, prompt)
            response = self.client.beta.chat.completions.parse(
                model=self.model_name,
                messages=payload,
                response_format=response_schema,
                temperature=self.temperature,
            )
            return self._extract_parsed_response(response)
        except (openai.NotFoundError, openai.BadRequestError) as e:
            raise StructuredGenerationUnsupportedError() from e

    async def _call_api_async(
        self, prompt: str, system_instruction: str, response_schema: type[BaseModel]
    ) -> BaseModel:
        openai = importlib.import_module("openai")

        try:
            payload = self._build_message_payload(system_instruction, prompt)
            response = await self.async_client.beta.chat.completions.parse(
                model=self.model_name,
                messages=payload,
                response_format=response_schema,
                temperature=self.temperature,
            )
            return self._extract_parsed_response(response)
        except (openai.NotFoundError, openai.BadRequestError) as e:
            raise StructuredGenerationUnsupportedError() from e

    def _call_api_fallback_sync(self, prompt: str, system_instruction: str) -> str:
        payload = self._build_message_payload(system_instruction, prompt)
        chat_completion_response = self.client.chat.completions.create(
            model=self.model_name,
            messages=payload,
            temperature=self.temperature,
        )
        return chat_completion_response.choices[0].message.content or "{}"

    async def _call_api_fallback_async(
        self, prompt: str, system_instruction: str
    ) -> str:
        payload = self._build_message_payload(system_instruction, prompt)
        chat_completion_response = await self.async_client.chat.completions.create(
            model=self.model_name,
            messages=payload,
            temperature=self.temperature,
        )
        return chat_completion_response.choices[0].message.content or "{}"

    def _extract_models_sync(self) -> Sequence[str]:
        unsupported = ("embedding", "dall-e", "tts", "whisper", "babbage", "davinci")

        def is_supported(m_id: str) -> bool:
            return not any(keyword in m_id.lower() for keyword in unsupported)

        return [
            model_item.id
            for model_item in self.client.models.list().data
            if is_supported(model_item.id)
        ]

    async def fetch_available_models(self) -> Sequence[str]:
        return await asyncio.to_thread(self._extract_models_sync)

    def filter_candidate_models(self, candidate_models: Sequence[str]) -> Sequence[str]:
        app_settings = read_app_settings().get("validation", {})
        invalid_keywords = tuple(app_settings.get("invalid_model_keywords", ()))
        valid_keywords = ("gpt-4", "gpt-3.5", "llama", "mixtral", "nemotron")

        filtered = [
            model_id
            for model_id in candidate_models
            if not any(invalid in model_id.lower() for invalid in invalid_keywords)
            and any(keyword in model_id for keyword in valid_keywords)
        ]

        filtered = list(self._filter_snapshot_models(filtered))

        candidates = filtered or candidate_models
        return sorted(candidates, reverse=True)[:25]
