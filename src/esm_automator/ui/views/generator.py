"""
UI for generating documents.

Handles uploading files, running the AI, and downloading the results.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import streamlit as st

from src.esm_automator.core.models import ExtractionReport
from src.esm_automator.ui.client import (
    create_custom_template,
    get_supported_extensions,
)
from src.esm_automator.ui.components.notifications import (
    show_error,
    show_success,
    with_graceful_error_handling,
)
from src.esm_automator.ui.components.results import (
    render_answers_and_missing_sections,
)
from src.esm_automator.ui.services import (
    ExportFormat,
    ExportHandler,
    increment_uploader_reset,
    send_generation_request,
)
from src.esm_automator.ui.state import app_state

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from src.esm_automator.ui.protocols import UploadedFileProtocol

__all__ = ["render_generator_tab_view"]


def _execute_extraction_spinner(
    target_document: str,
    custom_name: str,
    uploaded_files: Sequence[UploadedFileProtocol],
    template_author: str | None = None,
) -> None:
    with st.spinner("Generating document..."):
        chosen_engine = str(
            app_state.global_chosen_engine
            if app_state.global_chosen_engine is not None
            else "Gemini"
        )
        send_generation_request(
            target_document=target_document,
            chosen_engine=chosen_engine,
            uploaded_files=list(uploaded_files),
            custom_name=custom_name,
            template_author=template_author,
        )


@with_graceful_error_handling
def _handle_extraction_execution(
    target_document: str,
    custom_name: str,
    uploaded_files: Sequence[UploadedFileProtocol],
    template_author: str | None = None,
) -> None:
    active_task = app_state.active_background_task
    if active_task != "execute_pipeline":
        return

    _execute_extraction_spinner(
        target_document, custom_name, uploaded_files, template_author
    )
    app_state.active_background_task = None
    st.rerun()


def _render_step_one_upload(
    *,
    disabled: bool,
    target_document: str,
    custom_description: str | None = None,
    is_deleted_template: bool = False,
) -> tuple[str, list[UploadedFileProtocol]]:
    """Renders the file upload layout."""
    display_name = target_document
    st.header(f"1. Generate {display_name}")

    if is_deleted_template:
        st.warning(
            f"The {target_document} template has been deleted. "
            "You cannot run new analyses."
        )
        return "", []

    form_description = custom_description
    if form_description:
        st.markdown(form_description)

    reset_id = (
        app_state.uploader_reset_key if app_state.uploader_reset_key is not None else 0
    )
    uploaded_files = st.file_uploader(
        "Upload Reference Documents:",
        accept_multiple_files=True,
        type=get_supported_extensions(),
        key=f"generator_uploaded_files_{reset_id}",
        disabled=disabled,
    )

    custom_name = st.text_input(
        "Name (optional):",
        key="generator_task_custom_name",
        disabled=disabled,
    )

    if uploaded_files:
        trigger_generation = st.button(
            "Execute",
            key="button_run_pipeline_dmp",
            type="primary",
            width="stretch",
            disabled=disabled,
        )
    else:
        trigger_generation = st.button(
            "Execute",
            key="button_run_pipeline_custom",
            type="secondary",
            width="stretch",
            disabled=True,
        )

    if trigger_generation:
        for key in [
            "generator_report",
            "source_context",
            "pending_error",
        ]:
            st.session_state.pop(key, None)

        if custom_name:
            app_state.current_task_custom_name = str(custom_name)

        app_state.active_background_task = "execute_pipeline"
        st.rerun()

    return str(custom_name), list(uploaded_files or [])


def _render_step_three_download(
    *,
    target_document: str,
    task_id: str,
    disabled: bool,
) -> None:
    """Renders the download options."""
    is_missing_document = not target_document
    if is_missing_document:
        return

    st.header("3. Download Final Document")

    download_format_str = st.radio(
        "Choose Download Format",
        options=[ExportFormat.MARKDOWN, ExportFormat.WORD, ExportFormat.JSON],
        horizontal=True,
        disabled=disabled,
        key="download_format_radio",
    )

    base_name = f"{target_document}_completed"
    custom_name = app_state.current_task_custom_name

    if isinstance(custom_name, str) and custom_name.strip():
        clean_name = custom_name.strip()
        base_name = re.sub(r'[\\/:*?"<>|]', "_", clean_name)

    if not download_format_str:
        return

    export_format = ExportFormat(download_format_str)
    export_result = ExportHandler.get_export_data(task_id, export_format, base_name)
    if not export_result:
        show_error("Failed to generate document.")
        st.stop()

    st.download_button(
        label=export_result.label,
        data=export_result.data,
        file_name=export_result.file_name,
        mime=export_result.mime_type,
        type="primary",
        disabled=disabled,
        key="unified_download_button",
    )


def _render_recover_button(
    *,
    target_document: str,
    extracted: Mapping[str, str],
    missing: Sequence[str],
    disabled: bool,
) -> None:
    """Renders the button to recover a deleted template."""
    st.markdown("<br><br>", unsafe_allow_html=True)
    recover_clicked = st.button("Recover Template", disabled=disabled)

    if not recover_clicked:
        return

    question_texts = list(extracted.keys()) + list(missing)
    formatted_questions = [
        {"text": text, "default_answer": None} for text in question_texts
    ]
    author = app_state.global_author_name
    is_created = create_custom_template(
        target_document, formatted_questions, "", author
    )
    if not is_created:
        show_error("Failed to recover template.")
        return

    show_success(f"{target_document} has been recovered successfully!")
    increment_uploader_reset()
    st.rerun()


def render_generator_tab_view(
    *,
    disabled: bool,
    target_document: str,
    custom_description: str | None = None,
    template_author: str | None = None,
    is_deleted_template: bool = False,
) -> None:
    """Renders the main generation tab."""
    pass
    custom_name, uploaded_files = _render_step_one_upload(
        disabled=disabled,
        target_document=target_document,
        custom_description=custom_description,
        is_deleted_template=is_deleted_template,
    )

    raw_report = app_state.generator_report
    if raw_report:
        report = (
            ExtractionReport(**raw_report)
            if isinstance(raw_report, dict)
            else cast("ExtractionReport", raw_report)
        )

        # logic decoupled in results.py
        render_answers_and_missing_sections(disabled=disabled)
        st.markdown("---")

        missing_question = report.missing_information
        extracted_answers = report.extracted_answers

        task_id = (
            app_state.current_task_id
            if app_state.current_task_id is not None
            else ""
        )
        _render_step_three_download(
            target_document=target_document,
            task_id=task_id,
            disabled=disabled,
        )

        if is_deleted_template:
            _render_recover_button(
                target_document=target_document,
                extracted=extracted_answers,
                missing=missing_question,
                disabled=disabled,
            )

    _handle_extraction_execution(
        target_document=target_document,
        custom_name=custom_name,
        uploaded_files=uploaded_files,
        template_author=template_author,
    )
