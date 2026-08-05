"""
Sidebar navigation and history UI.

Builds the left-hand menu for switching views and managing past tasks.
"""

from __future__ import annotations

import logging
import uuid
from typing import TYPE_CHECKING, Final

import streamlit as st

from src.esm_automator.core.models import TaskId, TaskProfile
from src.esm_automator.ui.client import (
    delete_historical_task,
    fetch_all_historical_tasks,
    fetch_original_uploads,
    get_task_profile,
    rename_historical_task,
)
from src.esm_automator.ui.components.notifications import (
    show_error,
    show_success,
    with_graceful_error_handling,
)
from src.esm_automator.ui.components.results import extract_source_assets
from src.esm_automator.ui.services import increment_uploader_reset
from src.esm_automator.ui.state import AppRoute, app_state

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

__all__ = [
    "purge_active_view",
    "render_historical_sidebar",
    "render_management_controls",
]

logger: Final[logging.Logger] = logging.getLogger(__name__)


def _update_session_state_with_task(
    task_id: str, job_details_payload: TaskProfile
) -> None:
    app_state.current_task_id = task_id
    app_state.generator_report = (
        job_details_payload.report if job_details_payload.report else None
    )
    app_state.source_context = job_details_payload.source_context
    app_state.current_task_custom_name = job_details_payload.custom_name

    target_doc = job_details_payload.target_document
    if target_doc:
        app_state.historical_target_document = str(target_doc)
        app_state.selected_template = str(target_doc)


def purge_active_view() -> None:
    increment_uploader_reset()
    active_view_session_keys = [
        "generator_report",
        "source_context",
        "current_task_id",
        "current_task_custom_name",
        "generator_uploaded_files",
        "generator_task_custom_name",
    ]
    for key_to_purge in active_view_session_keys:
        st.session_state.pop(key_to_purge, None)


def _resolve_selected_task_id(run_name: str) -> str | None:
    if run_name == AppRoute.SELECT_PAST_RUN:
        purge_active_view()
        return None

    task_id_mapping = app_state.task_mapping
    if not isinstance(task_id_mapping, dict):
        return None

    selected_job_data = task_id_mapping.get(run_name)
    if not isinstance(selected_job_data, TaskProfile):
        return None

    return str(selected_job_data.task_id)


@with_graceful_error_handling
def _on_history_change(widget_key: str = "history_selectbox") -> None:
    currently_selected_historical_run: str | None = st.session_state.get(widget_key)
    if not currently_selected_historical_run:
        return

    task_id = _resolve_selected_task_id(currently_selected_historical_run)
    if not task_id:
        return

    job_details_payload = get_task_profile(task_identifier=TaskId(uuid.UUID(task_id)))
    if not isinstance(job_details_payload, TaskProfile):
        return

    _update_session_state_with_task(task_id, job_details_payload)

    current_page = app_state.selected_template
    if current_page in {
        AppRoute.OVERVIEW,
        AppRoute.SETTINGS,
        AppRoute.TRACKER,
        AppRoute.REVIEW,
    }:
        app_state.selected_template = AppRoute.README


@with_graceful_error_handling
def _on_delete_click(task_id: str | None) -> None:
    if not task_id:
        return
    success = delete_historical_task(task_id)
    if not success:
        show_error("Failed to delete task from backend database")
        return
    show_success("Run deleted successfully!")
    purge_active_view()
    st.session_state.history_selectbox = AppRoute.SELECT_PAST_RUN


def _find_active_selection_option(
    mapping: Mapping[str, TaskProfile], active_id: str | None
) -> str:
    if not active_id:
        return AppRoute.SELECT_PAST_RUN

    matching_opts = [
        opt for opt, task in mapping.items() if str(task.task_id) == str(active_id)
    ]
    if not matching_opts:
        return AppRoute.SELECT_PAST_RUN

    return matching_opts[0]


@with_graceful_error_handling
def _on_rename_click(task_id: str | None, input_key: str) -> None:
    if not task_id:
        return

    new_name = st.session_state.get(input_key)
    if not new_name:
        return

    success = rename_historical_task(task_id, str(new_name))
    if not success:
        show_error("Failed to rename task from backend database")
        return

    show_success("Run renamed successfully!")
    app_state.current_task_custom_name = new_name
    st.session_state[input_key] = ""
    st.session_state[f"is_renaming_{task_id}"] = False


def _toggle_rename_mode(
    item_id: str, state: bool, input_key: str | None = None
) -> None:
    st.session_state[f"is_renaming_{item_id}"] = state
    if state:
        st.session_state[f"is_deleting_{item_id}"] = False
    elif input_key:
        st.session_state.pop(input_key, None)


def _render_rename_controls(
    item_id: str,
    on_rename: Callable[..., None],
    rename_input_key: str,
    rename_btn_key: str,
) -> None:
    st.text_input("New Name", key=rename_input_key, label_visibility="collapsed")
    col1, col2 = st.columns(2)
    col1.button(
        "Save",
        key=f"save_{rename_btn_key}",
        type="primary",
        width="stretch",
        on_click=on_rename,
        args=(item_id, rename_input_key),
    )
    col2.button(
        "Cancel",
        key=f"cancel_{rename_btn_key}",
        width="stretch",
        on_click=_toggle_rename_mode,
        args=(item_id, False, rename_input_key),
    )


def _render_delete_warning(item_type: str, item_author: str | None) -> None:
    current_author = (
        app_state.global_author_name if app_state.global_author_name is not None else ""
    )
    is_foreign_author = item_author and current_author != item_author
    if is_foreign_author:
        st.warning(
            f"This {item_type.lower()} was created by {item_author}. Delete anyway?"
        )
    else:
        st.warning(f"Are you sure you want to delete this {item_type.lower()}?")


def _render_delete_buttons(
    item_id: str,
    item_type: str,
    on_delete: Callable[..., None],
    delete_btn_key: str,
    item_author: str | None,
) -> None:
    is_deleting = st.session_state.get(f"is_deleting_{item_id}", False)
    if not is_deleting:

        def _start_delete(i_id: str) -> None:
            st.session_state[f"is_deleting_{i_id}"] = True
            st.session_state[f"is_renaming_{i_id}"] = False

        st.button(
            "Delete",
            key=delete_btn_key,
            type="secondary",
            width="stretch",
            on_click=_start_delete,
            args=(item_id,),
        )
        return

    _render_delete_warning(item_type, item_author)

    def _confirm_delete(i_id: str) -> None:
        st.session_state[f"is_deleting_{i_id}"] = False
        on_delete(i_id)

    def _cancel_delete(i_id: str) -> None:
        st.session_state[f"is_deleting_{i_id}"] = False

    del_col1, del_col2 = st.columns(2)
    del_col1.button(
        "Confirm",
        key=f"confirm_{delete_btn_key}",
        type="primary",
        width="stretch",
        on_click=_confirm_delete,
        args=(item_id,),
    )
    del_col2.button(
        "Cancel",
        key=f"cancel_{delete_btn_key}",
        width="stretch",
        on_click=_cancel_delete,
        args=(item_id,),
    )


def _render_run_source_documents(item_id: str, item_type: str) -> None:
    if item_type != "Run":
        return

    source_context = str(
        app_state.source_context if app_state.source_context is not None else ""
    )
    source_files = extract_source_assets(source_context=source_context)
    if not source_files:
        return

    st.markdown("---")

    with st.popover("View Source Documents", use_container_width=True):
        st.markdown("**Original Documents:**")
        for file_name in source_files:
            st.markdown(f"- `{file_name}`")

    original_zip_bytes = fetch_original_uploads(item_id)
    if not original_zip_bytes:
        return

    st.download_button(
        label="Download Original Documents (.zip)",
        data=original_zip_bytes,
        file_name=f"original_uploads_{item_id[:8]}.zip",
        mime="application/zip",
        use_container_width=True,
    )


def render_management_controls(
    item_id: str | None,
    item_type: str,
    on_delete: Callable[..., None],
    on_rename: Callable[..., None],
    disabled: bool,
    rename_input_key: str = "rename_input",
    delete_btn_key: str = "delete_btn",
    rename_btn_key: str = "rename_btn",
    item_author: str | None = None,
) -> None:
    if not item_id or disabled:
        return

    with st.sidebar.expander(f"Manage {item_type}"):
        is_renaming = st.session_state.get(f"is_renaming_{item_id}", False)
        is_deleting = st.session_state.get(f"is_deleting_{item_id}", False)

        if is_renaming:
            _render_rename_controls(
                item_id, on_rename, rename_input_key, rename_btn_key
            )
            return

        if not is_deleting:
            st.button(
                "Rename",
                key=f"start_{rename_btn_key}",
                use_container_width=True,
                on_click=_toggle_rename_mode,
                args=(item_id, True),
            )
        _render_delete_buttons(
            item_id, item_type, on_delete, delete_btn_key, item_author
        )
        _render_run_source_documents(item_id, item_type)


def render_historical_sidebar(*, disabled: bool) -> None:
    st.sidebar.markdown(
        "<div style='font-size: 0.75rem; font-weight: 700; "
        "letter-spacing: 0.05em; color: #6b7280; text-transform: uppercase; "
        "margin-top: 2rem; margin-bottom: 0.5rem; padding-left: 12px;'>"
        "Session Management</div>",
        unsafe_allow_html=True,
    )

    past_tasks = fetch_all_historical_tasks()
    completed_historical_tasks = []
    if past_tasks is not None:
        completed_historical_tasks = [
            task for task in past_tasks if task.status == "COMPLETED"
        ]

    def _format_task_label(task: TaskProfile) -> str:
        return str(task.custom_name or "Unnamed Job")

    task_display_options = {
        _format_task_label(task): task for task in completed_historical_tasks
    }

    app_state.task_mapping = task_display_options
    available_selection_options = [
        AppRoute.SELECT_PAST_RUN,
        *task_display_options.keys(),
    ]

    currently_active_task_id = app_state.current_task_id
    current_page = app_state.selected_template

    active_opt = _find_active_selection_option(
        task_display_options, currently_active_task_id
    )
    current_index = 0
    if active_opt in available_selection_options:
        current_index = available_selection_options.index(active_opt)

    dynamic_key = f"history_selectbox_{current_page}_{currently_active_task_id}"

    st.sidebar.selectbox(
        "Reload a past analysis:",
        options=available_selection_options,
        index=current_index,
        key=dynamic_key,
        on_change=_on_history_change,
        args=(dynamic_key,),
        disabled=disabled,
    )

    run_author = None

    render_management_controls(
        item_id=currently_active_task_id,
        item_type="Run",
        on_delete=_on_delete_click,
        on_rename=_on_rename_click,
        disabled=disabled,
        rename_input_key="rename_run_input",
        delete_btn_key="delete_run_sidebar_btn",
        rename_btn_key="rename_run_sidebar_btn",
        item_author=run_author,
    )
