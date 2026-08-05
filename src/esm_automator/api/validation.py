"""
API endpoints for validating AI provider credentials.

This file tests API keys by sending a small test message to the AI provider and checking
the response. It instantiates provider services directly, using composition
over inheritance.

Key Functions:
- evaluate_connection_error: Determines if an error is due to a bad key, network issue,
  or something else.
- validate_provider_connection: Tests if the provided connection credentials are valid.
- discover_provider_connection: Attempts to find a working provider connection.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Final

from src.esm_automator.core.config import read_prompts_yaml
from src.esm_automator.core.models import (
    ConnectionDiscoveryPayload,
    ConnectionDiscoveryResult,
    ConnectionTestPayload,
    ConnectionTestResult,
    VerificationTest,
)
from src.esm_automator.core.providers import _REGISTRY
from src.esm_automator.core.providers.registry import (
    determine_optimal_provider_sequence,
)

if TYPE_CHECKING:
    from src.esm_automator.core.providers.base import LLMProvider

from src.esm_automator.core.config import read_app_settings

_app_settings = read_app_settings()
_SUCCESS_PROMPT = _app_settings.get(
    "success_check_prompt", "Respond with a valid JSON object where success is true."
)

PROVIDER_API_ERRORS: Final[frozenset[str]] = frozenset(
    {
        "APIError",
        "HTTPStatusError",
        "RequestError",
        "NotFoundError",
        "BadRequestError",
        "ClientError",
        "AuthenticationError",
        "AuthError",
    }
)


def _is_provider_api_error(exception: Exception) -> bool:
    exception_name = type(exception).__name__
    return any(error in exception_name for error in PROVIDER_API_ERRORS)


def evaluate_connection_error(exception: BaseException, model_name: str) -> str:
    response = getattr(exception, "response", None)
    status_code = getattr(
        response,
        "status_code",
        getattr(exception, "status_code", getattr(exception, "code", None)),
    )

    error_mapping = {
        401: "Auth failed. Verify API Key.",
        403: "Auth failed. Verify API Key.",
        429: "Quota exceeded or rate limited.",
        404: f"Model '{model_name}' is unsupported by this API key or unavailable.",
    }

    if status_code in error_mapping:
        return error_mapping[status_code]

    err_str = str(exception).lower()
    msg_dispatch = {
        "unexpected model name format": f"Model '{model_name}' has invalid format.",
    }

    matched_msg = next(
        (msg for key, msg in msg_dispatch.items() if key in err_str), None
    )
    return matched_msg or f"Failed: {exception!s}"


async def _test_single_model_async(
    provider: str, api_key: str, base_url: str | None, model: str
) -> str | Exception | None:
    is_unregistered = provider not in _REGISTRY
    if is_unregistered:
        return None

    provider_keyword_args: dict[str, str] = {
        "api_key": api_key,
        "model_name": model,
    }
    if base_url:
        provider_keyword_args["base_url"] = base_url

    try:
        provider_client = _REGISTRY[provider](**provider_keyword_args)
        yaml_config = read_prompts_yaml()
        await provider_client.generate_structured_async(
            prompt=str(_SUCCESS_PROMPT),
            system_instruction=yaml_config.PROMPT_VALIDATION_SYSTEM,
            response_schema=VerificationTest,
        )
        return model
    except (ValueError, RuntimeError, OSError) as core_error:
        return core_error
    except Exception as provider_exception:
        return provider_exception


async def _resolve_candidates_async(
    payload: ConnectionTestPayload,
    provider_instance: LLMProvider,
) -> list[str] | None:
    if payload.model_name:
        return [payload.model_name]

    fetched_models = await provider_instance.fetch_available_models()
    if not fetched_models:
        return None

    return list(provider_instance.filter_candidate_models(fetched_models))


async def validate_provider_connection(
    payload: ConnectionTestPayload,
) -> ConnectionTestResult:
    if not payload.api_key:
        return ConnectionTestResult(success=False, error_message="Missing API Key")

    provider_factory = _REGISTRY.get(payload.provider)
    if not provider_factory:
        return ConnectionTestResult(
            success=False, error_message="Unregistered Provider"
        )

    try:
        kwargs: dict[str, str] = {"api_key": payload.api_key}
        if payload.base_url:
            kwargs["base_url"] = payload.base_url
        provider_instance = provider_factory(**kwargs)

        candidates = await _resolve_candidates_async(payload, provider_instance)
        if not candidates:
            return ConnectionTestResult(
                success=False,
                error_message="No compatible chat models found for this API key.",
            )

        tasks = [
            asyncio.wait_for(
                _test_single_model_async(
                    payload.provider, payload.api_key, payload.base_url, model
                ),
                timeout=5.0,
            )
            for model in candidates
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        verified_models = [result for result in results if isinstance(result, str)]

        if not verified_models:
            errors = [result for result in results if isinstance(result, Exception)]
            if errors:
                error_msg = evaluate_connection_error(errors[0], candidates[0])
                return ConnectionTestResult(success=False, error_message=error_msg)

            error_message = (
                "All fetched models failed validation. "
                "Ensure models support structured JSON."
            )
            return ConnectionTestResult(success=False, error_message=error_message)

        return ConnectionTestResult(success=True, available_models=verified_models)
    except (ValueError, RuntimeError, OSError) as core_error:
        return ConnectionTestResult(success=False, error_message=str(core_error))
    except Exception as provider_exception:
        if _is_provider_api_error(provider_exception):
            error_msg = evaluate_connection_error(provider_exception, payload.provider)
        else:
            error_msg = f"Unexpected connection error: {provider_exception}"
        return ConnectionTestResult(success=False, error_message=error_msg)


async def discover_provider_connection(
    payload: ConnectionDiscoveryPayload,
) -> ConnectionDiscoveryResult:
    last_error_message = ""

    if payload.providers:
        target_providers = payload.providers
    else:
        sequence, _ = determine_optimal_provider_sequence(
            payload.api_key, payload.base_url or ""
        )
        target_providers = list(sequence)

    tasks = []
    for provider in target_providers:
        test_payload = ConnectionTestPayload(
            api_key=payload.api_key,
            provider=provider,
            base_url=payload.base_url,
            model_name=payload.model_name,
        )
        tasks.append(validate_provider_connection(test_payload))

    results = await asyncio.gather(*tasks, return_exceptions=True)

    for provider, response in zip(target_providers, results, strict=False):
        if isinstance(response, BaseException):
            continue
        if response.success:
            return ConnectionDiscoveryResult(
                success=True,
                provider=provider,
                available_models=response.available_models,
            )
        if not last_error_message and response.error_message:
            last_error_message = response.error_message

    return ConnectionDiscoveryResult(
        success=False,
        error_message=last_error_message or "All providers failed validation.",
    )
