from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, cast

import streamlit as st

from src.esm_automator.core.models import ConfigState, ExtractionReport, TaskProfile


class AppRoute(StrEnum):
    OVERVIEW = "OVERVIEW"
    SETTINGS = "SETTINGS"
    TRACKER = "TRACKER"
    REVIEW = "REVIEW"
    README = "README"
    SELECT_TEMPLATE = "Select a template..."
    SELECT_PAST_RUN = "Select a past run..."


class AppState:
    """Wrapper for Streamlit's session state."""

    def _get(self, key: str, default: object | None = None) -> object | None:
        return cast("object | None", st.session_state.get(key, default))

    def _set(self, key: str, value: object | None) -> None:
        if value is None:
            st.session_state.pop(key, None)
        else:
            st.session_state[key] = value

    @property
    def generator_report(self) -> ExtractionReport | Mapping[str, Any] | None:
        return cast(
            "ExtractionReport | Mapping[str, Any] | None", self._get("generator_report")
        )

    @generator_report.setter
    def generator_report(
        self, value: ExtractionReport | Mapping[str, Any] | None
    ) -> None:
        self._set("generator_report", value)

    @property
    def current_task_id(self) -> str | None:
        return cast("str | None", self._get("current_task_id"))

    @current_task_id.setter
    def current_task_id(self, value: str | None) -> None:
        self._set("current_task_id", value)

    @property
    def source_context(self) -> str | None:
        return cast("str | None", self._get("source_context"))

    @source_context.setter
    def source_context(self, value: str | None) -> None:
        self._set("source_context", value)

    @property
    def selected_template(self) -> str | None:
        return cast("str | None", self._get("selected_template"))

    @selected_template.setter
    def selected_template(self, value: str | None) -> None:
        self._set("selected_template", value)

    @property
    def active_background_task(self) -> str | None:
        return cast("str | None", self._get("active_background_task"))

    @active_background_task.setter
    def active_background_task(self, value: str | None) -> None:
        self._set("active_background_task", value)

    @property
    def job_running(self) -> bool:
        return cast("bool", self._get("job_running", False))

    @job_running.setter
    def job_running(self, value: bool) -> None:
        self._set("job_running", value)

    @property
    def current_task_custom_name(self) -> str | None:
        return cast("str | None", self._get("current_task_custom_name"))

    @current_task_custom_name.setter
    def current_task_custom_name(self, value: str | None) -> None:
        self._set("current_task_custom_name", value)

    @property
    def local_config_state(self) -> ConfigState | None:
        return cast("ConfigState | None", self._get("local_config_state"))

    @local_config_state.setter
    def local_config_state(self, value: ConfigState | None) -> None:
        self._set("local_config_state", value)

    @property
    def task_mapping(self) -> Mapping[str, TaskProfile] | None:
        return cast("Mapping[str, TaskProfile] | None", self._get("task_mapping"))

    @task_mapping.setter
    def task_mapping(self, value: Mapping[str, TaskProfile] | None) -> None:
        self._set("task_mapping", value)

    @property
    def global_author_name(self) -> str | None:
        return cast("str | None", self._get("global_author_name"))

    @global_author_name.setter
    def global_author_name(self, value: str | None) -> None:
        self._set("global_author_name", value)

    @property
    def uploader_reset_key(self) -> int:
        return cast("int", self._get("uploader_reset_key", 0))

    @uploader_reset_key.setter
    def uploader_reset_key(self, value: int) -> None:
        self._set("uploader_reset_key", value)

    @property
    def global_chosen_engine(self) -> str | None:
        return cast("str | None", self._get("global_chosen_engine"))

    @global_chosen_engine.setter
    def global_chosen_engine(self, value: str | None) -> None:
        self._set("global_chosen_engine", value)

    @property
    def engine_config(self) -> Mapping[str, Any] | None:
        return cast("Mapping[str, Any] | None", self._get("engine_config"))

    @engine_config.setter
    def engine_config(self, value: Mapping[str, Any] | None) -> None:
        self._set("engine_config", value)

    @property
    def fetched_provider_models(self) -> Sequence[str]:
        return cast("Sequence[str]", self._get("fetched_provider_models", []))

    @fetched_provider_models.setter
    def fetched_provider_models(self, value: Sequence[str]) -> None:
        self._set("fetched_provider_models", value)

    @property
    def pending_error(self) -> str | None:
        return cast("str | None", self._get("pending_error"))

    @pending_error.setter
    def pending_error(self, value: str | None) -> None:
        self._set("pending_error", value)

    @property
    def pending_toast(self) -> str | None:
        return cast("str | None", self._get("pending_toast"))

    @pending_toast.setter
    def pending_toast(self, value: str | None) -> None:
        self._set("pending_toast", value)

    @property
    def temp_api_key(self) -> str | None:
        return cast("str | None", self._get("temp_api_key"))

    @temp_api_key.setter
    def temp_api_key(self, value: str | None) -> None:
        self._set("temp_api_key", value)

    @property
    def temp_api_name(self) -> str | None:
        return cast("str | None", self._get("temp_api_name"))

    @temp_api_name.setter
    def temp_api_name(self, value: str | None) -> None:
        self._set("temp_api_name", value)

    @property
    def temp_api_model_manual(self) -> str | None:
        return cast("str | None", self._get("temp_api_model_manual"))

    @temp_api_model_manual.setter
    def temp_api_model_manual(self, value: str | None) -> None:
        self._set("temp_api_model_manual", value)

    @property
    def temp_api_base_url(self) -> str | None:
        return cast("str | None", self._get("temp_api_base_url"))

    @temp_api_base_url.setter
    def temp_api_base_url(self, value: str | None) -> None:
        self._set("temp_api_base_url", value)

    @property
    def historical_target_document(self) -> str | None:
        return cast("str | None", self._get("historical_target_document"))

    @historical_target_document.setter
    def historical_target_document(self, value: str | None) -> None:
        self._set("historical_target_document", value)

    @property
    def run_state(self) -> str | None:
        return cast("str | None", self._get("run_state"))

    @run_state.setter
    def run_state(self, value: str | None) -> None:
        self._set("run_state", value)

    @property
    def available_models(self) -> Sequence[str] | None:
        return cast("Sequence[str] | None", self._get("available_models"))

    @available_models.setter
    def available_models(self, value: Sequence[str] | None) -> None:
        self._set("available_models", value)

    @property
    def temp_api_provider(self) -> str | None:
        return cast("str | None", self._get("temp_api_provider"))

    @temp_api_provider.setter
    def temp_api_provider(self, value: str | None) -> None:
        self._set("temp_api_provider", value)

    @property
    def temp_api_model_dropdown(self) -> str | None:
        return cast("str | None", self._get("temp_api_model_dropdown"))

    @temp_api_model_dropdown.setter
    def temp_api_model_dropdown(self, value: str | None) -> None:
        self._set("temp_api_model_dropdown", value)

    @property
    def connection_error_message(self) -> str | None:
        return cast("str | None", self._get("connection_error_message"))

    @connection_error_message.setter
    def connection_error_message(self, value: str | None) -> None:
        self._set("connection_error_message", value)

    @property
    def pending_template_context(self) -> dict[str, str] | None:
        return cast("dict[str, str] | None", self._get("pending_template_context"))

    @pending_template_context.setter
    def pending_template_context(self, value: dict[str, str] | None) -> None:
        self._set("pending_template_context", value)

    @property
    def generator_task_custom_name(self) -> str | None:
        return cast("str | None", self._get("generator_task_custom_name"))

    @generator_task_custom_name.setter
    def generator_task_custom_name(self, value: str | None) -> None:
        self._set("generator_task_custom_name", value)

    def clear(self) -> None:
        st.session_state.clear()


app_state = AppState()
