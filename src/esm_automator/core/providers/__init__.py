"""
LLM provider implementations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from src.esm_automator.core.providers.base import (
    LLMProvider,
    ProviderArgs,
)
from src.esm_automator.core.providers.gemini import GeminiProvider
from src.esm_automator.core.providers.openai import OpenAIProvider
from src.esm_automator.core.providers.registry import (
    _REGISTRY,
    determine_optimal_provider_sequence,
    get_provider,
    register_provider,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__: Final[Sequence[str]] = [
    "_REGISTRY",
    "GeminiProvider",
    "LLMProvider",
    "OpenAIProvider",
    "ProviderArgs",
    "determine_optimal_provider_sequence",
    "get_provider",
    "register_provider",
]
