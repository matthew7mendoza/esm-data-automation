"""
Registry for managing and resolving LLM providers.

Provides a registry to retrieve and manage different AI providers
based on application settings.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, Unpack

from src.esm_automator.core.config import PipelineSettings, settings_engine
from src.esm_automator.core.providers.anthropic import AnthropicProvider
from src.esm_automator.core.providers.gemini import GeminiProvider
from src.esm_automator.core.providers.openai import OpenAIProvider

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from src.esm_automator.core.providers.base import LLMProvider, ProviderArgs

_REGISTRY: Final[dict[str, Callable[..., LLMProvider]]] = {}


def register_provider(name: str, provider_factory: Callable[..., LLMProvider]) -> None:
    _REGISTRY[name.lower()] = provider_factory


BUILTIN_PROVIDERS = {
    "anthropic": "anthropic",
    "gemini": "gemini",
    "openai": "openai",
    "nvidia": "nemotron",
    "nemotron": "nemotron",
}

_KEY_PREFIX_MAP: Final[Mapping[str, tuple[str, str | None]]] = {
    "AIza": ("gemini", None),
    "sk-ant-": ("anthropic", None),
    "nvapi-": ("nemotron", None),
    "gsk_": ("openai", "https://api.groq.com/openai/v1"),
}


def _detect_provider_from_key(raw_key: str) -> tuple[str, str | None]:
    return next(
        (cfg for pfx, cfg in _KEY_PREFIX_MAP.items() if raw_key.startswith(pfx)),
        ("openai", None),
    )


def determine_optimal_provider_sequence(
    raw_api_key: str, provided_base_url: str
) -> tuple[Sequence[str], str]:
    detected_provider, detected_url = _detect_provider_from_key(raw_api_key)
    active_base_url = provided_base_url or detected_url or ""

    sequence = [
        provider_key for provider_key in _REGISTRY if provider_key != detected_provider
    ]
    if detected_provider in _REGISTRY:
        sequence.insert(0, detected_provider)

    return sequence, active_base_url


def get_provider(
    name: str | None = None,
    active_config: PipelineSettings | None = None,
    **kwargs: Unpack[ProviderArgs],
) -> LLMProvider:
    active_system_configuration = active_config or settings_engine.get_current()
    raw_provider_choice = name or active_system_configuration.main_provider
    provider_name = raw_provider_choice.lower()

    if "temperature" not in kwargs:
        kwargs["temperature"] = active_system_configuration.llm_temperature

    custom_keys_map = {
        key.lower(): key for key in active_system_configuration.custom_key_providers
    }
    matched_custom_key = custom_keys_map.get(provider_name)

    if matched_custom_key is not None:
        custom_providers = active_system_configuration.custom_key_providers
        custom_provider_type = custom_providers[matched_custom_key].lower()
        if custom_provider_type not in _REGISTRY:
            raise ValueError(
                f"Custom provider type '{custom_provider_type}' for key "
                f"'{matched_custom_key}' is not registered."
            )

        custom_api_key_value = active_system_configuration.custom_api_keys.get(
            matched_custom_key
        )
        factory_keyword_arguments = (
            {"api_key": custom_api_key_value, **kwargs}
            if custom_api_key_value
            else {**kwargs}
        )

        custom_models = getattr(active_system_configuration, "custom_key_models", {})
        if matched_custom_key in custom_models:
            factory_keyword_arguments["model_name"] = custom_models[matched_custom_key]

        custom_urls = getattr(active_system_configuration, "custom_key_base_urls", {})
        if matched_custom_key in custom_urls:
            factory_keyword_arguments["base_url"] = custom_urls[matched_custom_key]

        return _REGISTRY[custom_provider_type](**factory_keyword_arguments)

    active_env = active_system_configuration.env_secrets

    if provider_name not in _REGISTRY and provider_name in BUILTIN_PROVIDERS:
        raise ValueError(
            f"Provider '{provider_name}' is known but lacks valid API keys."
        )

    if provider_name not in _REGISTRY:
        register_dynamic_providers(active_system_configuration)

    if provider_name not in _REGISTRY:
        raise ValueError(
            f"Unknown provider '{provider_name}'. Supported: "
            f"{', '.join(get_active_providers(active_system_configuration))}"
        )

    expected_env_key = f"{provider_name.upper()}_API_KEY"

    custom_keys = getattr(active_system_configuration, "custom_api_keys", {})
    api_key_value = (
        kwargs.get("api_key")
        or custom_keys.get(provider_name)
        or active_env.get(expected_env_key, "")
    )

    kwargs["api_key"] = api_key_value

    return _REGISTRY[provider_name](**kwargs)


def _nemotron_factory(**kwargs: Unpack[ProviderArgs]) -> LLMProvider:
    active_config = settings_engine.get_current()
    api_key_value = kwargs.get("api_key") or active_config.env_secrets.get(
        "NVIDIA_API_KEY", ""
    )
    if not api_key_value:
        raise ValueError(
            "Execution failed: Missing NVIDIA_API_KEY value in environment."
        )
    return OpenAIProvider(
        api_key=api_key_value,
        model_name=kwargs.get("model_name", "nvidia/nemotron-4-340b-instruct"),
        base_url=kwargs.get("base_url", "https://integrate.api.nvidia.com/v1"),
        temperature=kwargs.get("temperature", 0.0),
    )


register_provider("anthropic", AnthropicProvider)
register_provider("gemini", GeminiProvider)
register_provider("openai", OpenAIProvider)
register_provider("nemotron", _nemotron_factory)


def _create_dynamic_factory(
    prefix: str, active_env: Mapping[str, str | None]
) -> Callable[..., LLMProvider]:
    def dynamic_factory(**kwargs: Unpack[ProviderArgs]) -> LLMProvider:
        api_key = (
            kwargs.get("api_key")
            or str(active_env.get(f"{prefix}_API_KEY", "")).strip()
        )
        base_url = (
            kwargs.get("base_url")
            or str(active_env.get(f"{prefix}_BASE_URL", "")).strip()
        )
        model_name = (
            kwargs.get("model_name")
            or str(active_env.get(f"{prefix}_MODEL", "")).strip()
        )
        explicit_provider = (
            str(active_env.get(f"{prefix}_PROVIDER", "")).strip().lower()
        )
        temperature = kwargs.get("temperature", 0.0)

        if explicit_provider == "anthropic":
            return AnthropicProvider(
                api_key=api_key,
                model_name=model_name if model_name else "claude-sonnet-5",
                temperature=temperature,
            )
        if explicit_provider == "gemini":
            return GeminiProvider(
                api_key=api_key,
                model_name=model_name if model_name else "gemini-1.5-pro",
                temperature=temperature,
            )
        if explicit_provider == "nemotron":
            return _nemotron_factory(
                api_key=api_key,
                model_name=model_name if model_name else "meta/llama-3.1-405b-instruct",
                temperature=temperature,
            )

        return OpenAIProvider(
            api_key=api_key,
            base_url=base_url if base_url else None,
            model_name=model_name if model_name else "gpt-4o",
            temperature=temperature,
        )

    return dynamic_factory


def register_dynamic_providers(active_config: PipelineSettings | None = None) -> None:
    active_config = active_config or settings_engine.get_current()
    active_env = active_config.env_secrets

    valid_keys = (
        env_key
        for env_key in active_env
        if env_key.endswith("_API_KEY")
        and env_key not in {"CUSTOM_PROVIDER_API_KEY", "ESM_API_KEY"}
    )

    for key in valid_keys:
        prefix = key[: -len("_API_KEY")]
        provider_name = prefix.lower()

        if provider_name not in _REGISTRY and provider_name not in BUILTIN_PROVIDERS:
            register_provider(
                provider_name, _create_dynamic_factory(prefix, active_env)
            )


def get_active_providers(
    active_config: PipelineSettings | None = None,
) -> Sequence[str]:
    active_config = active_config or settings_engine.get_current()
    active_env = active_config.env_secrets
    active_providers = []

    provider_to_env_keys = {
        provider_val: [
            f"{alias.upper()}_API_KEY"
            for alias, target in BUILTIN_PROVIDERS.items()
            if target == provider_val
        ]
        for provider_val in set(BUILTIN_PROVIDERS.values())
    }

    for provider in _REGISTRY:
        expected_keys = provider_to_env_keys.get(provider)

        is_dynamic_provider = expected_keys is None
        is_configured_builtin = bool(
            expected_keys and any(active_env.get(env_key) for env_key in expected_keys)
        )

        if is_dynamic_provider or is_configured_builtin:
            active_providers.append(provider)

    return active_providers


register_dynamic_providers()
