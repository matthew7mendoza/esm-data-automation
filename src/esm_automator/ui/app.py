"""
Main entry point for the Streamlit app.

Connects UI components, handles navigation, and sets up the layout.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from collections.abc import Callable

import streamlit as st

from src.esm_automator.ui.client import (
    delete_custom_template,
    fetch_active_settings,
    fetch_available_engines,
    fetch_server_templates,
    rename_custom_template,
)
from src.esm_automator.ui.components.notifications import (
    render_global_notifications,
    show_error,
    show_success,
    with_graceful_error_handling,
)
from src.esm_automator.ui.components.sidebar import (
    purge_active_view,
    render_historical_sidebar,
    render_management_controls,
)
from src.esm_automator.ui.state import AppRoute, app_state
from src.esm_automator.ui.views.generator import render_generator_tab_view
from src.esm_automator.ui.views.overview import render_overview_view
from src.esm_automator.ui.views.settings import render_settings_view
from src.esm_automator.ui.views.task_review import render_review_view
from src.esm_automator.ui.views.tracker import render_tracker_view

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from src.esm_automator.ui.protocols import TemplateMetadata

__all__ = ["main"]

logger: Final[logging.Logger] = logging.getLogger(__name__)
STATIC_PAGES: Final[set[str]] = {
    AppRoute.OVERVIEW,
    AppRoute.SETTINGS,
    AppRoute.TRACKER,
    AppRoute.REVIEW,
}


@with_graceful_error_handling
def _on_template_selected(widget_key: str = "template_selectbox") -> None:
    is_job_running = app_state.job_running
    has_background_task = app_state.active_background_task
    if is_job_running or has_background_task:
        return
    new_value = st.session_state.get(widget_key)
    if not new_value or new_value == AppRoute.SELECT_TEMPLATE:
        return
    purge_active_view()
    st.session_state.history_selectbox = AppRoute.SELECT_PAST_RUN
    app_state.selected_template = new_value


@with_graceful_error_handling
def _on_delete_template(template_name: str | None) -> None:
    if not template_name:
        return
    if delete_custom_template(template_name):
        show_success("Template deleted successfully!")
        app_state.selected_template = AppRoute.OVERVIEW
        st.session_state.template_selectbox = AppRoute.SELECT_TEMPLATE
    else:
        show_error(f"Failed to delete template {template_name}")


@with_graceful_error_handling
def _on_rename_template(template_name: str | None, input_key: str) -> None:
    if not template_name:
        return
    new_name = st.session_state.get(input_key)
    if not new_name:
        return
    if rename_custom_template(template_name, str(new_name)):
        show_success("Template renamed successfully!")
        app_state.selected_template = str(new_name).upper()
        st.session_state.pop(input_key, None)
    else:
        show_error("Failed to rename template")


def render_layout(
    selected_page: str,
    is_running: bool,
    available_templates: Mapping[str, TemplateMetadata],
    is_historical_run: bool,
    valid_pages: set[str],
    current_task_id: str | None,
    current_task_custom_name: str | None,
    run_state: str,
) -> None:
    st.sidebar.markdown(
        "<div class='sidebar-header'>Your Profile</div>",
        unsafe_allow_html=True,
    )
    st.sidebar.text_input(
        "Global Author Name",
        key="global_author_name",
        label_visibility="collapsed",
        placeholder="Your Name (Recommended)",
        disabled=is_running,
    )
    st.sidebar.divider()

    btn_type: Literal["primary", "secondary"] = (
        "primary" if selected_page == AppRoute.OVERVIEW else "secondary"
    )
    if st.sidebar.button(
        "Overview",
        key="page_overview",
        type=btn_type,
        width="stretch",
        disabled=is_running,
    ):
        app_state.selected_template = AppRoute.OVERVIEW
        st.rerun()

    template_names = list(available_templates.keys())
    if template_names:
        options_list = list(template_names)
        is_active_template = selected_page in template_names and not is_historical_run

        if is_active_template:
            current_index = options_list.index(selected_page)
        else:
            options_list.insert(0, AppRoute.SELECT_TEMPLATE)
            is_valid_custom = selected_page not in template_names
            is_not_static = selected_page not in STATIC_PAGES
            if is_valid_custom and is_not_static:
                options_list.append(selected_page)
            current_index = 0

        dynamic_key = f"template_selectbox_{selected_page}_{is_historical_run}"

        st.sidebar.selectbox(
            "Select Template",
            options=options_list,
            index=current_index,
            disabled=is_running,
            key=dynamic_key,
            on_change=_on_template_selected,
            args=(dynamic_key,),
            format_func=lambda opt: (
                f"{opt} (by {available_templates[opt].author})"
                if available_templates.get(opt) and available_templates[opt].author
                else opt
            ),
        )

        if not is_historical_run and selected_page not in STATIC_PAGES:
            template_info = available_templates.get(selected_page)
            if template_info and template_info.is_custom:
                render_management_controls(
                    item_id=selected_page,
                    item_type="Template",
                    on_delete=_on_delete_template,
                    on_rename=_on_rename_template,
                    disabled=is_running,
                    rename_input_key="rename_template_input",
                    delete_btn_key="delete_template_sidebar_btn",
                    rename_btn_key="rename_template_sidebar_btn",
                    item_author=template_info.author or None,
                )

    render_historical_sidebar(disabled=is_running)

    st.sidebar.markdown(
        "<div class='sidebar-header mt-2'>Settings</div>",
        unsafe_allow_html=True,
    )
    btn_type_settings: Literal["primary", "secondary"] = (
        "primary" if selected_page == AppRoute.SETTINGS else "secondary"
    )
    if st.sidebar.button(
        "Settings & Customization",
        key="page_settings_navigation",
        type=btn_type_settings,
        width="stretch",
        disabled=is_running,
    ):
        app_state.selected_template = AppRoute.SETTINGS
        st.rerun()

    dispatch_map: dict[str, Callable[..., None]] = {
        AppRoute.REVIEW: render_review_view,
        AppRoute.SETTINGS: render_settings_view,
        AppRoute.OVERVIEW: render_overview_view,
        AppRoute.TRACKER: render_tracker_view,
    }

    renderer = dispatch_map.get(selected_page)
    if renderer:
        renderer(disabled=is_running)
    else:
        if current_task_id:
            short_task_id = str(current_task_id)[:8]
            custom_name = current_task_custom_name or f"Job {short_task_id}"
            st.markdown(f"### Active Run: **{custom_name}**")

        template_info_selected = available_templates.get(selected_page)
        desc = template_info_selected.description if template_info_selected else None
        auth = template_info_selected.author if template_info_selected else None
        render_generator_tab_view(
            disabled=is_running,
            target_document=selected_page,
            custom_description=desc,
            template_author=auth,
            is_deleted_template=selected_page not in valid_pages,
        )

    if run_state == "executing":
        st.rerun()


def main() -> None:
    st.set_page_config(
        page_title="ESM Form Automation",
        layout="centered",
        initial_sidebar_state="expanded",
    )

    css_path = Path(__file__).parent / "assets" / "styles.css"
    with open(css_path, encoding="utf-8") as file_handle:
        st.markdown(f"<style>{file_handle.read()}</style>", unsafe_allow_html=True)

    current_task_id: str | None = st.query_params.get("task_id")
    if current_task_id:
        app_state.current_task_id = current_task_id
        app_state.selected_template = AppRoute.REVIEW
        st.query_params.clear()
    else:
        current_task_id = app_state.current_task_id

    raw_selected_page: str = str(
        app_state.selected_template
        if app_state.selected_template is not None
        else AppRoute.OVERVIEW
    )
    is_running: bool = bool(app_state.active_background_task)
    historical_target: str | None = app_state.historical_target_document
    run_state: str = str(
        app_state.run_state if app_state.run_state is not None else "idle"
    )
    current_task_custom_name: str | None = app_state.current_task_custom_name

    st.session_state.setdefault("generator_report", None)
    st.session_state.setdefault("source_context", None)
    st.session_state.setdefault("job_running", False)
    st.session_state.setdefault("current_task_id", current_task_id)
    st.session_state.setdefault("current_task_custom_name", current_task_custom_name)
    st.session_state.setdefault("run_state", run_state)
    st.session_state.setdefault("selected_template", raw_selected_page)

    if "engine_config" not in st.session_state:
        engine_data = fetch_available_engines()
        st.session_state.setdefault("engine_config", engine_data)
        builtin = list(engine_data.get("builtin_engines", []))
        custom = list(engine_data.get("custom_engines", []))
        st.session_state.setdefault("available_models", builtin + custom)

    if "local_config_state" not in st.session_state:
        fetched_config = fetch_active_settings()
        if fetched_config:
            app_state.local_config_state = fetched_config

    available_models: Sequence[str] = (
        app_state.available_models if app_state.available_models is not None else []
    )
    if "global_chosen_engine" not in st.session_state and available_models:
        config_state_val = app_state.local_config_state
        if config_state_val is not None:
            backend_engine = getattr(config_state_val, "global_chosen_engine", None)
        else:
            backend_engine = None
        app_state.global_chosen_engine = (
            backend_engine if backend_engine else available_models[0]
        )

    available_templates: Mapping[str, TemplateMetadata] = fetch_server_templates()
    valid_pages: set[str] = STATIC_PAGES | set(available_templates.keys())

    is_historical_run: bool = bool(current_task_id)

    if (
        is_historical_run
        and historical_target
        and raw_selected_page != historical_target
    ):
        purge_active_view()
        is_historical_run = False
        current_task_id = None
        app_state.current_task_id = None

    if raw_selected_page in valid_pages or is_historical_run:
        selected_page: str = raw_selected_page
    else:
        selected_page = AppRoute.OVERVIEW

    if selected_page != raw_selected_page:
        app_state.selected_template = selected_page

    render_layout(
        selected_page=selected_page,
        is_running=is_running,
        available_templates=available_templates,
        is_historical_run=is_historical_run,
        valid_pages=valid_pages,
        current_task_id=current_task_id,
        current_task_custom_name=current_task_custom_name,
        run_state=run_state,
    )

    render_global_notifications()


if __name__ == "__main__":
    main()
