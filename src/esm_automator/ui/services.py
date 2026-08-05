"""
Logic for background tasks.

Manages background processes triggered by the UI, like fetching models or running tasks.
"""

from __future__ import annotations

import json
import time
import uuid
from enum import StrEnum
from typing import TYPE_CHECKING

import streamlit as st
from pydantic import ValidationError

from src.esm_automator.core.models import CustomKeyForm, TaskId, TaskProfile, TaskStatus
from src.esm_automator.ui.client import (
    commit_runtime_update,
    discover_connection,
    export_task,
    fetch_active_settings,
    generate_document,
    get_task_profile,
)
from src.esm_automator.ui.components.notifications import with_graceful_error_handling
from src.esm_automator.ui.state import app_state

if TYPE_CHECKING:
    from collections.abc import Sequence

    from src.esm_automator.ui.protocols import (
        UploadedFileProtocol,
    )

__all__ = [
    "ExportFormat",
    "ExportHandler",
    "increment_uploader_reset",
    "perform_add_key_task",
    "perform_fetch_models_task",
    "send_generation_request",
]


class ExportFormat(StrEnum):
    JSON = "JSON (.json)"
    MARKDOWN = "Markdown (.md)"
    WORD = "Microsoft Word (.docx)"


class ExportResult:
    def __init__(self, data: bytes, label: str, file_name: str, mime_type: str) -> None:
        self.data = data
        self.label = label
        self.file_name = file_name
        self.mime_type = mime_type


class ExportHandler:
    @staticmethod
    def get_export_data(
        task_id: str, format_type: ExportFormat, base_name: str
    ) -> ExportResult | None:
        if format_type == ExportFormat.JSON:
            data = export_task(task_id, "json")
            if not data:
                return None
            return ExportResult(
                data,
                "Download Document (.json)",
                f"{base_name}.json",
                "application/json",
            )
        if format_type == ExportFormat.MARKDOWN:
            data = export_task(task_id, "markdown")
            if not data:
                return None
            return ExportResult(
                data, "Download Document (.md)", f"{base_name}.md", "text/markdown"
            )
        data = export_task(task_id, "docx")
        if not data:
            return None
        return ExportResult(
            data,
            "Download Document (.docx)",
            f"{base_name}.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )


def increment_uploader_reset() -> None:
    reset_key = (
        app_state.uploader_reset_key if app_state.uploader_reset_key is not None else 0
    )
    if isinstance(reset_key, int):
        app_state.uploader_reset_key = reset_key + 1
    else:
        app_state.uploader_reset_key = 1


def _surface_backend_warnings(*, payload: TaskProfile | None) -> None:
    """Shows warnings from the backend to the user."""
    if not payload:
        return
    # No warnings in TaskProfile? If there were, they would be an attribute.
    # We can skip for now if it doesn't exist on the model.
    pass


def _save_completed_generation(
    task_profile: TaskProfile, returned_task_id: str
) -> None:
    app_state.generator_report = task_profile.report
    app_state.source_context = task_profile.source_context
    app_state.current_task_id = returned_task_id
    app_state.current_task_custom_name = task_profile.custom_name


def _poll_generation_task(
    validated_task_id: TaskId,
    returned_task_id: str,
) -> TaskProfile:
    """Waits for the task to finish."""
    local_config = app_state.local_config_state
    max_attempts = (
        getattr(local_config, "polling_max_attempts", 300) if local_config else 300
    )
    delay_seconds = (
        getattr(local_config, "polling_delay_seconds", 2.0) if local_config else 2.0
    )

    for _ in range(max_attempts):
        task_profile = get_task_profile(task_identifier=validated_task_id)
        if not task_profile:
            raise RuntimeError(
                "Lost communication tracking link with backend processing!"
            )

        current_status = task_profile.status
        if current_status == TaskStatus.FAILED:
            raise RuntimeError(f"Processing routine crashed: {task_profile.detail}")

        if current_status != TaskStatus.COMPLETED:
            time.sleep(delay_seconds)
            continue

        _save_completed_generation(task_profile, returned_task_id)
        return task_profile

    raise RuntimeError("Task timed out.")


def _build_request_data(
    target_document: str,
    chosen_engine: str,
    custom_name: str,
    template_author: str | None = None,
) -> dict[str, str]:
    data: dict[str, str] = {
        "target_doc": target_document,
        "model_provider": chosen_engine,
        "custom_name": custom_name,
    }
    global_author = app_state.global_author_name
    if global_author:
        data["author"] = global_author
    elif template_author:
        data["author"] = template_author

    local_config = app_state.local_config_state
    if local_config:
        data["settings_json"] = json.dumps(local_config.model_dump())

    historical_report = app_state.generator_report
    if (
        historical_report
        and isinstance(historical_report, dict)
        and "extracted_answers" in historical_report
    ):
        data["existing_answers"] = json.dumps(historical_report["extracted_answers"])

    if app_state.current_task_id:
        data["task_id"] = str(app_state.current_task_id)

    return data


def send_generation_request(
    *,
    target_document: str,
    chosen_engine: str,
    uploaded_files: list[UploadedFileProtocol],
    custom_name: str = "",
    template_author: str | None = None,
) -> None:
    """Sends the generation request to the backend."""
    st.session_state.audit_metrics = None

    files_data: Sequence[tuple[str, tuple[str, bytes | str, str]]] = [
        ("files", (upload_file.name, upload_file.getvalue(), upload_file.type))
        for upload_file in uploaded_files
    ]

    request_data = _build_request_data(
        target_document, chosen_engine, custom_name, template_author
    )
    generation_response = generate_document(request_data, files_data)

    if generation_response is None:
        raise RuntimeError("Backend processing failure or connection timeout.")

    returned_task_id = str(generation_response.task_id)
    if not returned_task_id:
        raise RuntimeError("Invalid task response from processing node.")

    validated_task_id = TaskId(uuid.UUID(returned_task_id))
    status_container = st.empty()

    try:
        task_profile = _poll_generation_task(validated_task_id, returned_task_id)
        status_container.empty()
        _surface_backend_warnings(payload=task_profile)
        st.success("Answers successfully written!")
    except RuntimeError:
        status_container.empty()
        raise


def _process_successful_custom_key_addition(
    key: str, name: str, provider: str, model: str, base_url: str
) -> None:
    local_state = app_state.local_config_state
    if not local_state:
        return

    updated_state = local_state.model_copy(
        update={
            "api_key_input": key,
            "custom_key_name": name,
            "recognized_provider": provider,
            "global_chosen_engine": name,
            "custom_key_providers": {
                **local_state.custom_key_providers,
                name: provider,
            },
            "custom_key_models": {**local_state.custom_key_models, name: model}
            if model
            else local_state.custom_key_models,
            "custom_key_base_urls": {**local_state.custom_key_base_urls, name: base_url}
            if base_url
            else local_state.custom_key_base_urls,
        }
    )

    is_saved = commit_runtime_update(updated_state)
    if not is_saved:
        st.session_state.pending_error = "Network failure while saving API key."
        return

    fetched_state = fetch_active_settings()
    if not fetched_state:
        st.session_state.pending_error = "Failed to synchronize with backend."
        return

    app_state.local_config_state = fetched_state
    app_state.global_chosen_engine = name
    st.session_state.pending_toast = f"Successfully registered {name}!"
    st.session_state.clear_api_form = True
    app_state.engine_config = None


def _process_connection_test_loop(
    api_key: str, name: str, model: str, base_url: str, providers: Sequence[str]
) -> None:
    success, successful_provider, error, verified_models = discover_connection(
        api_key, providers, base_url, model
    )

    if not success:
        st.session_state.pending_error = f"Validation Failed: {error}"
        return

    has_verified_models = bool(verified_models)
    fallback_model = verified_models[0] if has_verified_models else model
    final_model = model if model else fallback_model

    if not final_model:
        st.session_state.pending_error = (
            f"Validation Failed: {successful_provider} returned no models."
        )
        return

    _process_successful_custom_key_addition(
        api_key, name, successful_provider, final_model, base_url
    )
    app_state.fetched_provider_models = []


def _build_custom_key_form(model_name: str) -> CustomKeyForm | None:
    try:
        return CustomKeyForm(
            api_key=(
                app_state.temp_api_key if app_state.temp_api_key is not None else ""
            ).strip(),
            name=(
                app_state.temp_api_name if app_state.temp_api_name is not None else ""
            ).strip(),
            model=model_name.strip(),
            base_url=(
                app_state.temp_api_base_url
                if app_state.temp_api_base_url is not None
                else ""
            ).strip(),
            provider=(
                app_state.temp_api_provider
                if app_state.temp_api_provider is not None
                else ""
            ).strip(),
        )
    except ValidationError:
        return None


@with_graceful_error_handling
def perform_add_key_task() -> None:
    selected_dropdown_value = (
        app_state.temp_api_model_dropdown
        if app_state.temp_api_model_dropdown is not None
        else ""
    )
    is_manual_entry = selected_dropdown_value == "Other / Enter Manually..."
    model_name = (
        (
            app_state.temp_api_model_manual
            if app_state.temp_api_model_manual is not None
            else ""
        )
        if is_manual_entry
        else selected_dropdown_value
    )

    form = _build_custom_key_form(model_name)
    if not form:
        st.session_state.pending_toast = "API Key, Name, and Model are required."
        return

    with st.spinner("Validating custom API key..."):
        target_providers = [form.provider] if form.provider else []

        _process_connection_test_loop(
            form.api_key, form.name, form.model, form.base_url, target_providers
        )


def _handle_fetch_success(models: list[str], provider_name: str) -> None:
    app_state.fetched_provider_models = models
    app_state.temp_api_provider = provider_name
    st.session_state.pending_toast = f"Successfully fetched {len(models)} models."


def _try_fetch_from_providers(
    provider_sequence: list[str], api_key: str, base_url: str
) -> str | None:
    success, provider_name, error, models = discover_connection(
        api_key, provider_sequence, base_url
    )

    is_valid_provider_response = success and bool(models)

    if is_valid_provider_response:
        _handle_fetch_success(list(models), provider_name)
        return None

    return error or "Failed to connect to any provider."


@with_graceful_error_handling
def perform_fetch_models_task() -> None:
    with st.spinner("Fetching available models..."):
        api_key = (
            app_state.temp_api_key if app_state.temp_api_key is not None else ""
        ).strip()
        base_url = (
            app_state.temp_api_base_url
            if app_state.temp_api_base_url is not None
            else ""
        ).strip()

        if not api_key:
            st.session_state.pending_toast = "Please provide an API Key first."
            return

        target_providers: list[str] = []
        fetch_error = _try_fetch_from_providers(target_providers, api_key, base_url)
        if fetch_error is None:
            return

        if fetch_error:
            st.session_state.pending_error = f"Fetch Failed: {fetch_error}"
            return

        st.session_state.pending_toast = (
            "Failed to fetch models. Check your API key and base URL."
        )
