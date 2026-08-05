"""
Abstract base class and types for LLM providers.

Defines the interface that all AI providers must implement to ensure compatibility.
"""

from __future__ import annotations

import abc
import importlib
import json
import re
from typing import TYPE_CHECKING, TypedDict, cast

import httpx
from pydantic import BaseModel
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from src.esm_automator.core.models import (
    JsonDict,
    StructuredGenerationUnsupportedError,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _is_retryable_error(exception: BaseException) -> bool:
    if isinstance(exception, httpx.RequestError):
        return True
    try:
        openai = importlib.import_module("openai")

        if isinstance(
            exception,
            (
                openai.APIConnectionError,
                openai.InternalServerError,
                openai.RateLimitError,
            ),
        ):
            return True
    except ImportError:
        pass
    return False


with_network_retries = retry(
    retry=retry_if_exception(_is_retryable_error),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    stop=stop_after_attempt(5),
    reraise=True,
)


def _strip_markdown_json(text: str) -> str:
    """
    Regex Breakdown:
    - `^` and `$`: Anchors to the very beginning and end of the string.
    - ````(?:json)?`: Matches the opening triple backticks, optionally
      followed by "json" (non-capturing).
    - `\\s*`: Ignores any whitespace or newlines before the payload.
    - `(.*?)`: The main capture group (Group 1). Captures the actual
      JSON payload lazily.
    - `\\s*````$: Ignores whitespace before the closing triple backticks.
    - `\1`: We replace the entire matched string with just Group 1 (the JSON).
    """
    return re.sub(
        r"^```(?:json)?\s*(.*?)\s*```$",
        r"\1",
        text.strip(),
        flags=re.DOTALL,
    ).strip()


def _build_fallback_system_instruction(
    system_instruction: str, schema_json: JsonDict
) -> str:
    return (
        f"{system_instruction}\n\n"
        "CRITICAL INSTRUCTION: You MUST format your entire response as a "
        "valid JSON object matching this schema:\n"
        f"{json.dumps(schema_json)}\n\n"
        "Do NOT wrap the JSON in markdown blocks (e.g. ```json). "
        "Output raw JSON only."
    )


class LLMProvider(abc.ABC):
    @with_network_retries
    def generate_structured[ResponseModelType: BaseModel](
        self,
        *,
        prompt: str,
        system_instruction: str,
        response_schema: type[ResponseModelType],
    ) -> ResponseModelType:
        try:
            return cast(
                "ResponseModelType",
                self._call_api_sync(prompt, system_instruction, response_schema),
            )
        except StructuredGenerationUnsupportedError:
            fallback_instruction = _build_fallback_system_instruction(
                system_instruction, response_schema.model_json_schema()
            )
            raw_text = self._call_api_fallback_sync(prompt, fallback_instruction)
            clean_json_text = _strip_markdown_json(raw_text)
            return response_schema.model_validate_json(clean_json_text)

    @with_network_retries
    async def generate_structured_async[ResponseModelType: BaseModel](
        self,
        *,
        prompt: str,
        system_instruction: str,
        response_schema: type[ResponseModelType],
    ) -> ResponseModelType:
        try:
            return cast(
                "ResponseModelType",
                await self._call_api_async(prompt, system_instruction, response_schema),
            )
        except StructuredGenerationUnsupportedError:
            fallback_instruction = _build_fallback_system_instruction(
                system_instruction, response_schema.model_json_schema()
            )
            raw_text = await self._call_api_fallback_async(prompt, fallback_instruction)
            clean_json_text = _strip_markdown_json(raw_text)
            return response_schema.model_validate_json(clean_json_text)

    @abc.abstractmethod
    def _call_api_sync(
        self, prompt: str, system_instruction: str, response_schema: type[BaseModel]
    ) -> BaseModel: ...

    @abc.abstractmethod
    async def _call_api_async(
        self, prompt: str, system_instruction: str, response_schema: type[BaseModel]
    ) -> BaseModel: ...

    def _call_api_fallback_sync(self, prompt: str, system_instruction: str) -> str:
        raise NotImplementedError("Fallback generation not supported by this provider.")

    async def _call_api_fallback_async(
        self, prompt: str, system_instruction: str
    ) -> str:
        raise NotImplementedError("Fallback generation not supported by this provider.")

    @property
    def supports_temperature(self) -> bool:
        return True

    @abc.abstractmethod
    async def fetch_available_models(self) -> Sequence[str]: ...

    @abc.abstractmethod
    def filter_candidate_models(
        self, candidate_models: Sequence[str]
    ) -> Sequence[str]: ...

    def _filter_snapshot_models(self, models: Sequence[str]) -> Sequence[str]:
        return [model_id for model_id in models if not re.search(r"-\d{4}", model_id)]


class ProviderArgs(TypedDict, total=False):
    api_key: str | None
    model_name: str
    base_url: str | None
    temperature: float
