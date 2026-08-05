"""
UI for reviewing extraction results.

Displays the AI's answers and lets the user edit and save them.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import streamlit as st

from src.esm_automator.core.models import ExtractionReport
from src.esm_automator.ui.client import update_task_report
from src.esm_automator.ui.components.notifications import (
    show_error,
    show_success,
)
from src.esm_automator.ui.state import app_state

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "render_answers_and_missing_sections",
]


def extract_source_assets(*, source_context: str | None) -> Sequence[str]:
    if not source_context:
        return []

    pattern = r"--- SOURCE CONTENT ASSET: (.*?) ---"
    return re.findall(pattern, source_context)


def _is_section_empty(
    index: int, keys_to_render: Sequence[str], sections_set: set[str]
) -> bool:
    for next_question in keys_to_render[index + 1 :]:
        return next_question in sections_set
    return True


def _render_section_header(question: str) -> None:
    header_style = "text-align: center; color: #111827; font-weight: 600;"
    st.markdown(
        f"<br><h5 style='{header_style}'>{question}</h5>",
        unsafe_allow_html=True,
    )


def _render_question_field(
    current_task_id: str,
    index: int,
    question: str,
    report: ExtractionReport,
    prefilled_set: set[str],
    disabled: bool,
    updated_extracted: dict[str, str],
) -> None:
    is_prefilled = question in prefilled_set
    label_text = f"{question}    *(Prefilled)*" if is_prefilled else question
    complete_answer_key = f"answer_review_{current_task_id}_{index}"

    val = report.extracted_answers.get(question, "")
    display_value = val.strip()

    user_val = st.text_area(
        label=label_text,
        value=display_value,
        key=complete_answer_key,
        disabled=disabled,
    )
    if user_val.strip() != display_value:
        updated_extracted[question] = user_val.strip()


def _render_review_document(
    current_task_id: str,
    report: ExtractionReport,
    disabled: bool,
    updated_extracted: dict[str, str],
) -> None:
    keys_to_render = (
        report.ordered_keys
        if report.ordered_keys
        else list(report.extracted_answers.keys())
    )
    sections_set = set(report.sections)
    prefilled_set = set(report.prefilled_keys)

    for index, question in enumerate(keys_to_render):
        if question in sections_set:
            is_empty = _is_section_empty(index, keys_to_render, sections_set)
            if not is_empty:
                _render_section_header(question)
            continue

        _render_question_field(
            current_task_id=current_task_id,
            index=index,
            question=question,
            report=report,
            prefilled_set=prefilled_set,
            disabled=disabled,
            updated_extracted=updated_extracted,
        )


def render_answers_and_missing_sections(*, disabled: bool = False) -> None:
    current_task_id = app_state.current_task_id
    raw_report = app_state.generator_report

    if not current_task_id:
        return
    if not isinstance(raw_report, ExtractionReport):
        if not isinstance(raw_report, dict):
            return
        report = ExtractionReport(**raw_report)
    else:
        report = raw_report

    if st.session_state.pop("show_save_toast", False):
        show_success("Changes saved successfully!")

    st.markdown(
        "<style>.stTextArea textarea[disabled] { background-color: #e5e7eb; }</style>",
        unsafe_allow_html=True,
    )

    st.header("2. Review Document")
    st.markdown("Review the document below. When done, press save.")

    with st.form(key=f"edit_form_{current_task_id}"):
        updated_extracted = dict(report.extracted_answers)

        _render_review_document(
            current_task_id=str(current_task_id),
            report=report,
            disabled=disabled,
            updated_extracted=updated_extracted,
        )

        col1, _ = st.columns([1, 4])
        save_button = col1.form_submit_button("Save Changes", disabled=disabled)

    if not save_button:
        return

    updated_missing = [
        question
        for question in (report.ordered_keys or report.extracted_answers.keys())
        if question not in set(report.sections)
        and not updated_extracted.get(question, "").strip()
    ]

    success = update_task_report(
        task_identifier=str(current_task_id),
        extracted_answers=updated_extracted,
        missing_information=updated_missing,
    )

    if not success:
        show_error("Failed to save changes to backend database.")
        return

    new_report = ExtractionReport(
        extracted_answers=updated_extracted,
        missing_information=updated_missing,
        ordered_keys=report.ordered_keys,
        sections=report.sections,
        prefilled_keys=report.prefilled_keys,
    )
    app_state.generator_report = new_report
    st.session_state.show_save_toast = True
    st.rerun()
