"""
Google Gemini provider implementation.

Handles communication with Google's Gemini API for the application.
"""

from __future__ import annotations

import asyncio
import importlib
import os
from functools import cache
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    from google import genai
    from google.genai import types
    from pydantic import BaseModel

from src.esm_automator.core.providers.base import LLMProvider


@cache
def get_gemini_client(api_key: str) -> genai.Client:
    genai_mod = importlib.import_module("google.genai")
    return cast("genai.Client", genai_mod.Client(api_key=api_key))


class GeminiProvider(LLMProvider):
    __slots__ = ("client", "model_name", "temperature")

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_name: str = "gemini-3.1-pro-preview",
        temperature: float = 0.0,
    ) -> None:
        api_key_value = api_key or os.environ.get("GEMINI_API_KEY", "")
        if not api_key_value:
            raise ValueError(
                "Execution failed: Missing GEMINI_API_KEY value in environment."
            )

        self.client = get_gemini_client(api_key=api_key_value)
        self.model_name = model_name
        self.temperature = temperature

    def __repr__(self) -> str:
        return f"GeminiProvider(model_name={self.model_name!r})"

    def __str__(self) -> str:
        return f"Gemini Provider Engine [Active Model: {self.model_name}]"

    def _build_generation_configuration(
        self, system_instruction_text: str, schema_type: type[BaseModel]
    ) -> types.GenerateContentConfig:
        types_mod = importlib.import_module("google.genai.types")
        return cast(
            "types.GenerateContentConfig",
            types_mod.GenerateContentConfig(
                system_instruction=system_instruction_text,
                response_mime_type="application/json",
                response_schema=schema_type,
                temperature=self.temperature,
            ),
        )

    def _extract_parsed_response(
        self,
        content_response: types.GenerateContentResponse,
        response_schema: type[BaseModel],
    ) -> BaseModel:
        parsed_response_data = content_response.parsed
        if parsed_response_data is not None:
            return cast("BaseModel", parsed_response_data)

        raw_text = content_response.text or ""
        try:
            return response_schema.model_validate_json(raw_text)
        except Exception as fallback_error:
            raise ValueError(
                "Failed to parse structured JSON response from Gemini engine: "
                f"{fallback_error}"
            ) from fallback_error

    def _call_api_sync(
        self, prompt: str, system_instruction: str, response_schema: type[BaseModel]
    ) -> BaseModel:
        generation_configuration = self._build_generation_configuration(
            system_instruction_text=system_instruction, schema_type=response_schema
        )
        content_response = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=generation_configuration,
        )
        return self._extract_parsed_response(content_response, response_schema)

    async def _call_api_async(
        self, prompt: str, system_instruction: str, response_schema: type[BaseModel]
    ) -> BaseModel:
        generation_configuration = self._build_generation_configuration(
            system_instruction_text=system_instruction, schema_type=response_schema
        )
        content_response = await self.client.aio.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=generation_configuration,
        )
        return self._extract_parsed_response(content_response, response_schema)

    def _is_model_supported(self, model_object: object) -> bool:
        supported_methods = getattr(
            model_object, "supported_generation_methods", None
        ) or getattr(model_object, "supported_actions", [])
        if not supported_methods:
            supported_methods = []

        valid_methods = ("generateContent", "generate_content")
        return any(method in supported_methods for method in valid_methods)

    def _extract_models_sync(self) -> Sequence[str]:
        supported_models = [
            model_item
            for model_item in self.client.models.list()
            if self._is_model_supported(model_item)
        ]
        clean_names = [
            getattr(model_item, "name", "").replace("models/", "")
            for model_item in supported_models
        ]
        return [name for name in clean_names if name]

    async def fetch_available_models(self) -> Sequence[str]:
        return await asyncio.to_thread(self._extract_models_sync)

    def filter_candidate_models(self, candidate_models: Sequence[str]) -> Sequence[str]:
        valid_keywords = ("flash", "pro")

        def is_valid(model_id: str) -> bool:
            has_valid_keyword = any(keyword in model_id for keyword in valid_keywords)
            is_not_v1 = "1.0" not in model_id
            return has_valid_keyword and is_not_v1

        filtered = [model_id for model_id in candidate_models if is_valid(model_id)]
        candidates = filtered or candidate_models
        return sorted(candidates, reverse=True)[:25]
