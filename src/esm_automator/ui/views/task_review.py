"""
UI for reviewing completed tasks.

Shows generated answers and allows manual corrections.
"""

from __future__ import annotations

import difflib
import logging
import time
import uuid
from typing import TYPE_CHECKING, Final

import streamlit as st

from src.esm_automator.core.models import (
    ExtractionReport,
    TaskId,
    TaskProfile,
    TaskStatus,
)
from src.esm_automator.ui.client import (
    approve_pending_update,
    export_task,
    fetch_pending_context,
    get_task_profile,
    update_task_report,
)
from src.esm_automator.ui.components.notifications import (
    show_error,
)
from src.esm_automator.ui.state import app_state

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["render_review_view"]

logger: Final[logging.Logger] = logging.getLogger(__name__)


def _handle_processing_status(status: str) -> None:
    st.session_state.is_extracting = True
    st.info(f"Task Status: {status}... Executing data extraction pipeline.")
    if st.button("Refresh Task Status", type="primary", width="stretch"):
        st.rerun()


def _poll_task_status(task_id: str) -> TaskProfile | None:
    task_status = get_task_profile(task_identifier=TaskId(uuid.UUID(task_id)))
    if not task_status:
        show_error(
            "Tracking code not found in the database. "
            "Are you sure you have the right link?"
        )
        return None

    status = task_status.status

    if status == TaskStatus.PENDING_REVIEW:
        return task_status

    if status in (TaskStatus.PENDING, TaskStatus.PROCESSING):
        _handle_processing_status(status)
        return None

    st.session_state.is_extracting = False

    if status == TaskStatus.FAILED:
        show_error(f"Task failed to generate: {task_status.detail or 'Unknown error'}")
        return None

    return task_status


def _handle_review_form(
    extracted_answers: Mapping[str, str],
    disabled: bool,
    report: ExtractionReport,
    task_id: str,
) -> None:
    edited_answers = {}
    with st.form(key="review_form"):
        for question, answer in extracted_answers.items():
            edited_answers[question] = st.text_area(
                label=question,
                value=str(answer),
                height=150,
                disabled=disabled,
            )

        col1, col2 = st.columns([1, 1])
        with col1:
            save_clicked = st.form_submit_button(
                "Commit Modifications", type="primary", width="stretch"
            )
        with col2:
            st.markdown(
                "<p style='text-align: center; font-size: 0.9em; color: gray; "
                "margin-top: 10px;'>"
                "Modifications will be committed to the database."
                "</p>",
                unsafe_allow_html=True,
            )

    if save_clicked:
        success = update_task_report(
            task_identifier=task_id,
            extracted_answers=edited_answers,
            missing_information=report.missing_information,
        )
        if success:
            updated_report = report.model_copy(
                update={"extracted_answers": edited_answers}
            )
            app_state.generator_report = updated_report
        else:
            show_error("Failed to save corrections to the database.")


def _render_export_options(task_id: str) -> None:
    st.markdown("### Export Metadata")
    st.markdown("Download extracted structure.")

    export_content = export_task(task_id, "markdown") or "Error loading markdown."

    dl_col1, dl_col2, dl_col3 = st.columns(3)
    with dl_col1:
        st.download_button(
            label="Download as README.md",
            data=export_content,
            file_name=f"README_{task_id[:8]}.md",
            mime="text/markdown",
            width="stretch",
        )
    with dl_col2:
        st.download_button(
            label="Download as DMP.txt",
            data=export_content,
            file_name=f"DMP_{task_id[:8]}.txt",
            mime="text/plain",
            width="stretch",
        )
    with dl_col3:
        if st.button("Create Custom Form Template", width="stretch"):
            st.query_params.clear()
            app_state.selected_template = "SETTINGS"
            st.rerun()


def render_review_view(*, disabled: bool) -> None:
    """Renders the review page."""

    task_id = app_state.current_task_id
    if not task_id:
        show_error("No Task ID provided.")
        return

    st.markdown(
        "<div style='text-align: center; margin-bottom: 2rem;'>"
        f"<h2>Review Dashboard: {task_id[:8]}</h2>"
        "</div>",
        unsafe_allow_html=True,
    )

    task_data = _poll_task_status(task_id)
    if not task_data:
        return

    status = task_data.status
    if status == TaskStatus.PENDING_REVIEW:
        _render_pending_review_ui(task_id)
        return

    report = task_data.report
    if not report:
        show_error("No report available.")
        return

    st.success("Document Extraction Complete")
    st.markdown("Verify extracted metadata below. Manual modifications are permitted.")

    _handle_review_form(
        report.extracted_answers,
        disabled,
        report,
        task_id,
    )

    st.divider()

    _render_export_options(task_id=task_id)


def _render_pending_review_ui(task_id: str) -> None:
    """Renders visual differences for pending updates."""
    st.info(
        "A new metadata update has been submitted and is waiting for your approval.",
    )

    contexts = fetch_pending_context(task_id)
    if not contexts:
        show_error("Failed to load the file differences from the server.")
        return

    original_text = str(contexts.get("original", ""))
    pending_text = str(contexts.get("pending", ""))

    st.markdown("### Review File Differences")
    st.markdown(
        "Please review the changes submitted from the scanner before proceeding."
    )

    original_lines = original_text.splitlines()
    pending_lines = pending_text.splitlines()

    difference_html = difflib.HtmlDiff().make_table(
        original_lines,
        pending_lines,
        "Current Database State",
        "Incoming Update",
        context=True,
        numlines=3,
    )

    st.components.v1.html(difference_html, height=500, scrolling=True)

    if st.button("Approve Overwrite & Run Update", type="primary"):
        success = approve_pending_update(task_id)
        if success:
            st.success(
                "Update approved! The system is now generating the new document."
            )
            time.sleep(1.5)
            st.rerun()
        else:
            show_error("Failed to approve the update. Please check network connection.")
