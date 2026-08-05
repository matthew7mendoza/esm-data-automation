"""
HTTP client for the backend server.

Connects the frontend UI to the backend API to save data, fetch history, and run tasks.
"""

from __future__ import annotations

import logging
import os
import urllib.parse
from typing import TYPE_CHECKING, Final, Literal, TypedDict, Unpack, cast, overload

import requests

from src.esm_automator.core.models import (
    ConfigState,
    ConnectionDiscoveryPayload,
    ConnectionDiscoveryResult,
    ConnectionTestPayload,
    ConnectionTestResult,
    JsonValue,
    TaskId,
    TaskProfile,
    TaskStatusResponse,
    TemplateDetailResponse,
    TemplateSummaryResponse,
    UiContentConfig,
)
from src.esm_automator.ui.protocols import TemplateMetadata

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

BACKEND_URL: Final[str] = os.getenv("ESM_BACKEND_URL", "http://localhost:8000")


class RequestKwargs(TypedDict, total=False):
    json: JsonValue
    data: Mapping[str, str]
    files: dict[str, tuple[str, bytes]] | list[tuple[str, tuple[str, bytes | str, str]]]
    params: Mapping[str, str]


__all__: Final[Sequence[str]] = [
    "approve_pending_update",
    "commit_runtime_update",
    "create_custom_template",
    "delete_custom_engine",
    "delete_historical_task",
    "discover_connection",
    "export_task",
    "extract_template_questions",
    "fetch_active_settings",
    "fetch_all_historical_tasks",
    "fetch_available_engines",
    "fetch_original_uploads",
    "fetch_pending_context",
    "fetch_server_templates",
    "generate_document",
    "get_task_profile",
    "rename_historical_task",
    "reset_settings",
    "test_connection",
    "update_task_report",
]

logger: Final[logging.Logger] = logging.getLogger(__name__)


@overload
def _safe_request(
    method: str,
    endpoint: str,
    error_context: str,
    timeout: int = 10,
    expected_status: int | tuple[int, ...] = 200,
    response_model: None = None,
    is_list_response: bool = False,
    **kwargs: Unpack[RequestKwargs],
) -> requests.Response | None: ...


@overload
def _safe_request[T](
    method: str,
    endpoint: str,
    error_context: str,
    timeout: int = 10,
    expected_status: int | tuple[int, ...] = 200,
    response_model: type[T] = ...,
    is_list_response: Literal[False] = False,
    **kwargs: Unpack[RequestKwargs],
) -> T | None: ...


@overload
def _safe_request[T](
    method: str,
    endpoint: str,
    error_context: str,
    timeout: int = 10,
    expected_status: int | tuple[int, ...] = 200,
    response_model: type[T] = ...,
    is_list_response: Literal[True] = ...,
    **kwargs: Unpack[RequestKwargs],
) -> list[T] | None: ...


def _safe_request[T](
    method: str,
    endpoint: str,
    error_context: str,
    timeout: int = 10,
    expected_status: int | tuple[int, ...] = 200,
    response_model: type[T] | None = None,
    is_list_response: bool = False,
    **kwargs: Unpack[RequestKwargs],
) -> T | list[T] | requests.Response | None:
    try:
        response = requests.request(
            method=method, url=f"{BACKEND_URL}{endpoint}", timeout=timeout, **kwargs
        )
    except requests.exceptions.ConnectionError as connection_error:
        logger.error(f"Network error during {error_context}: {connection_error}")
        return None
    except requests.exceptions.Timeout as timeout_error:
        logger.error(f"Timeout during {error_context}: {timeout_error}")
        return None
    except requests.exceptions.RequestException as generic_network_error:
        logger.error(f"General error during {error_context}: {generic_network_error}")
        return None

    expected_status_tuple: tuple[int, ...] = (
        (expected_status,) if isinstance(expected_status, int) else expected_status
    )

    is_status_unexpected = response.status_code not in expected_status_tuple
    if is_status_unexpected:
        logger.error(
            f"Failed {error_context} (Status {response.status_code}): {response.text}"
        )
        return None

    if response_model is not None:
        try:
            json_data = response.json()
            if is_list_response:
                if not isinstance(json_data, list):
                    logger.error(
                        f"Expected list response for {error_context}, "
                        f"got {type(json_data)}"
                    )
                    return None
                return [response_model(**item) for item in json_data]

            if not isinstance(json_data, dict):
                logger.error(
                    f"Expected dict response for {error_context}, got {type(json_data)}"
                )
                return None
            return response_model(**json_data)
        except requests.exceptions.JSONDecodeError as decode_error:
            logger.error(f"Invalid JSON from {error_context}: {decode_error}")
            return None
        except (ValueError, TypeError) as parse_error:
            logger.error(f"Failed to parse {error_context}: {parse_error}")
            return None

    return response


def fetch_server_templates() -> Mapping[str, TemplateMetadata]:
    summaries = _safe_request(
        "GET",
        "/api/templates",
        "template fetch",
        timeout=5,
        response_model=TemplateSummaryResponse,
        is_list_response=True,
    )
    if not summaries:
        return {}

    return {
        summary.name: TemplateMetadata(
            description=summary.description,
            author=summary.author or "",
            is_custom=summary.is_custom,
        )
        for summary in summaries
    }


def fetch_template_data(template_name: str) -> TemplateDetailResponse | None:
    return _safe_request(
        "GET",
        f"/api/templates/{template_name}",
        "template details fetch",
        timeout=5,
        response_model=TemplateDetailResponse,
    )


def fetch_active_settings() -> ConfigState | None:
    return _safe_request(
        "GET", "/api/settings", "settings fetch", timeout=5, response_model=ConfigState
    )


def commit_runtime_update(
    payload: Mapping[str, str | float | Mapping[str, str]] | ConfigState,
) -> bool:
    request_payload: JsonValue = (
        payload.model_dump()
        if isinstance(payload, ConfigState)
        else cast("dict[str, JsonValue]", dict(payload))
    )

    response = _safe_request(
        "PATCH", "/api/settings", "settings update", json=request_payload, timeout=5
    )
    return response is not None


def reset_settings() -> bool:
    response = _safe_request("POST", "/api/settings/reset", "settings reset", timeout=5)
    return response is not None


def test_connection(
    api_key: str, provider: str, base_url: str = "", model_name: str | None = None
) -> tuple[bool, str, Sequence[str]]:
    payload_obj = ConnectionTestPayload(
        api_key=api_key,
        provider=provider,
        base_url=base_url,
        model_name=model_name,
    )

    data = _safe_request(
        "POST",
        "/api/settings/test-connection",
        "connection test",
        json=payload_obj.model_dump(),
        timeout=45,
        response_model=ConnectionTestResult,
    )
    if not data:
        return False, "Failed to connect to backend validator.", []
    return data.success, data.error_message or "", data.available_models or []


def discover_connection(
    api_key: str,
    providers: Sequence[str] | None = None,
    base_url: str = "",
    model_name: str | None = None,
) -> tuple[bool, str, str, Sequence[str]]:
    payload_obj = ConnectionDiscoveryPayload(
        api_key=api_key,
        providers=list(providers) if providers else [],
        base_url=base_url,
        model_name=model_name,
    )

    data = _safe_request(
        "POST",
        "/api/settings/discover-connection",
        "connection discovery",
        json=payload_obj.model_dump(),
        timeout=60,
        response_model=ConnectionDiscoveryResult,
    )
    if not data:
        return False, "", "Failed to connect to backend validator.", []
    return (
        data.success,
        data.provider or "",
        data.error_message or "",
        data.available_models or [],
    )


def get_task_profile(*, task_identifier: TaskId) -> TaskProfile | None:
    return _safe_request(
        "GET",
        f"/api/tasks/{task_identifier}",
        "task profile fetch",
        timeout=5,
        response_model=TaskProfile,
    )


def fetch_all_historical_tasks() -> Sequence[TaskProfile]:
    return (
        _safe_request(
            "GET",
            "/api/tasks",
            "historical tasks fetch",
            timeout=10,
            response_model=TaskProfile,
            is_list_response=True,
        )
        or []
    )


def fetch_original_uploads(task_identifier: str) -> bytes | None:
    response = _safe_request(
        "GET",
        f"/api/tasks/{task_identifier}/download-original",
        "original uploads fetch",
        timeout=10,
    )
    return response.content if response else None


def update_task_report(
    *,
    task_identifier: str,
    extracted_answers: Mapping[str, str],
    missing_information: Sequence[str],
) -> bool:
    update_payload: dict[str, JsonValue] = {
        "extracted_answers": dict(extracted_answers),
        "missing_information": list(missing_information),
    }

    response = _safe_request(
        "PATCH",
        f"/api/tasks/{task_identifier}/report",
        "task report update",
        json=update_payload,
        timeout=5,
    )
    return response is not None


def extract_template_questions(
    file_bytes: bytes,
    file_name: str,
    model_provider: str,
) -> Sequence[str] | None:
    upload_files_payload = {"file": (file_name, file_bytes)}
    form_data_payload = {"model_provider": model_provider}

    response = _safe_request(
        "POST",
        "/api/templates/extract",
        "template extraction",
        files=upload_files_payload,
        data=form_data_payload,
        timeout=30,
    )
    if response is None:
        return None

    try:
        json_data = response.json()
        if isinstance(json_data, list):
            return [str(item) for item in json_data]
        return None
    except requests.exceptions.JSONDecodeError:
        return None


def create_custom_template(
    template_name: str,
    template_questions: Sequence[Mapping[str, str | bool | None]],
    template_description: str = "",
    author: str | None = None,
) -> bool:
    questions_list = [dict(q) for q in template_questions]
    creation_payload: dict[str, JsonValue] = {
        "name": template_name,
        "description": template_description,
        "questions": cast("list[JsonValue]", questions_list),
    }
    if author:
        creation_payload["author"] = author

    response = _safe_request(
        "POST",
        "/api/templates",
        "template creation",
        json=creation_payload,
        timeout=10,
        expected_status=201,
    )
    return response is not None


def approve_pending_update(task_identifier: str) -> bool:
    response = _safe_request(
        "POST",
        f"/api/tasks/{task_identifier}/approve",
        "pending update approval",
        timeout=10,
        expected_status=202,
    )
    return response is not None


def fetch_pending_context(task_identifier: str) -> dict[str, str] | None:
    response = _safe_request(
        "GET",
        f"/api/tasks/{task_identifier}/pending-context",
        "pending context fetch",
        timeout=10,
    )
    if response is None:
        return None
    try:
        json_data = response.json()
        if isinstance(json_data, dict):
            return {str(k): str(v) for k, v in json_data.items()}
        return None
    except requests.exceptions.JSONDecodeError:
        return None


def delete_historical_task(task_identifier: str) -> bool:
    response = _safe_request(
        "DELETE", f"/api/tasks/{task_identifier}", "task deletion", timeout=5
    )
    return response is not None


def rename_historical_task(task_identifier: str, new_name: str) -> bool:
    update_payload: dict[str, JsonValue] = {"custom_name": new_name}
    response = _safe_request(
        "PATCH",
        f"/api/tasks/{task_identifier}/rename",
        "task rename",
        json=update_payload,
        timeout=5,
    )
    return response is not None


def delete_custom_template(template_name: str) -> bool:
    encoded_name = urllib.parse.quote(template_name, safe="")
    response = _safe_request(
        "DELETE", f"/api/templates/{encoded_name}", "template deletion", timeout=5
    )
    return response is not None


def delete_custom_engine(engine_name: str) -> bool:
    encoded_name = urllib.parse.quote(engine_name)
    response = _safe_request(
        "DELETE", f"/api/config/engines/{encoded_name}", "engine deletion", timeout=5
    )
    return response is not None


def rename_custom_template(template_name: str, new_name: str) -> bool:
    encoded_name = urllib.parse.quote(template_name)
    update_payload: dict[str, JsonValue] = {"new_name": new_name}
    response = _safe_request(
        "PATCH",
        f"/api/templates/{encoded_name}",
        "template rename",
        json=update_payload,
        timeout=5,
    )
    return response is not None


def fetch_overview_content() -> UiContentConfig:
    return (
        _safe_request(
            "GET",
            "/api/content/overview",
            "overview content fetch",
            timeout=5,
            response_model=UiContentConfig,
        )
        or UiContentConfig()
    )


def generate_document(
    form_data: Mapping[str, str],
    files_payload: Sequence[tuple[str, tuple[str, bytes | str, str]]],
) -> TaskStatusResponse | None:
    return _safe_request(
        "POST",
        "/api/tasks/generate",
        "document generation",
        data=form_data,
        files=list(files_payload),
        timeout=180,
        expected_status=(200, 202),
        response_model=TaskStatusResponse,
    )


def get_supported_extensions() -> Sequence[str]:
    response = _safe_request("GET", "/api/config/extensions", "fetch extensions")
    if response:
        try:
            json_data = response.json()
            if isinstance(json_data, list):
                return [str(x) for x in json_data]
        except requests.exceptions.JSONDecodeError:
            pass
    return []


class EngineConfigData(TypedDict):
    builtin_engines: Sequence[str]
    custom_engines: Sequence[str]
    main_llm: str
    main_llm_supports_temperature: bool
    unsupported_temperature_engines: Sequence[str]


def fetch_available_engines() -> EngineConfigData:
    response = _safe_request("GET", "/api/config/engines", "fetch engines")
    if response:
        try:
            json_data = response.json()
            if isinstance(json_data, dict):
                return {
                    "builtin_engines": json_data.get("builtin_engines", []),
                    "custom_engines": json_data.get("custom_engines", []),
                    "main_llm": json_data.get("main_llm", ""),
                    "main_llm_supports_temperature": json_data.get(
                        "main_llm_supports_temperature", True
                    ),
                    "unsupported_temperature_engines": json_data.get(
                        "unsupported_temperature_engines", []
                    ),
                }
        except requests.exceptions.JSONDecodeError:
            pass
    return {
        "builtin_engines": [],
        "custom_engines": [],
        "main_llm": "",
        "main_llm_supports_temperature": True,
        "unsupported_temperature_engines": [],
    }


def export_task(task_id: str | TaskId, format_type: str) -> bytes | None:
    response = _safe_request(
        "GET",
        f"/api/tasks/{task_id}/export/{format_type}",
        f"task export {format_type}",
        timeout=30,
    )
    return response.content if response else None
