"""
UI for application settings.

Builds the configuration page for API keys, AI providers, and preferences.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, cast

import streamlit as st

from src.esm_automator.ui.client import (
    commit_runtime_update,
    create_custom_template,
    delete_custom_engine,
    extract_template_questions,
    fetch_active_settings,
    fetch_available_engines,
    fetch_overview_content,
    fetch_server_templates,
    fetch_template_data,
    get_supported_extensions,
    reset_settings,
)
from src.esm_automator.ui.components.notifications import (
    show_error,
    with_graceful_error_handling,
)
from src.esm_automator.ui.services import (
    increment_uploader_reset,
    perform_add_key_task,
    perform_fetch_models_task,
)
from src.esm_automator.ui.state import app_state

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from streamlit.delta_generator import DeltaGenerator

    from src.esm_automator.ui.protocols import ConfigState

__all__: Final[Sequence[str]] = ["render_settings_view"]


def _initialize_local_state() -> None:
    """Loads active settings into session state."""
    fetched = fetch_active_settings()
    if not fetched:
        st.warning(
            "Systems offline: Verification parameters isolated from backend API."
        )
        return
    app_state.local_config_state = fetched


def _queue_add_key_task() -> None:
    app_state.active_background_task = "add_key"


def _queue_fetch_models_task() -> None:
    app_state.active_background_task = "fetch_models"


@with_graceful_error_handling
def _remove_custom_engine_from_state(chosen_engine: str) -> None:
    is_deleted = delete_custom_engine(chosen_engine)

    if not is_deleted:
        st.session_state.pending_error = "Network failure while removing engine."
        st.rerun()
        return

    fetched = fetch_active_settings()
    if fetched:
        app_state.local_config_state = fetched
        if fetched.global_chosen_engine != chosen_engine:
            app_state.global_chosen_engine = fetched.global_chosen_engine
        else:
            builtin = _get_builtin_engines()
            custom = _get_custom_engines()
            engine_choices = list(builtin) + list(custom)
            app_state.global_chosen_engine = (
                engine_choices[0] if engine_choices else "gemini"
            )

    st.session_state.pending_toast = f"Removed custom engine {chosen_engine}"
    app_state.engine_config = None
    st.rerun()


def _get_active_engines_data() -> Mapping[str, object]:
    if "engine_config" not in st.session_state:
        app_state.engine_config = fetch_available_engines()
    return cast("dict[str, object]", app_state.engine_config)


def _get_builtin_engines() -> Sequence[str]:
    data = _get_active_engines_data()
    return cast("list[str]", data.get("builtin_engines", []))


def _get_custom_engines() -> Sequence[str]:
    data = _get_active_engines_data()
    return cast("list[str]", data.get("custom_engines", []))


def _get_main_llm() -> str:
    data = _get_active_engines_data()
    return str(data.get("main_llm", ""))


def _format_engine_name(engine_name: str) -> str:
    if engine_name == _get_main_llm():
        return f"{engine_name.upper()} (Main)"
    is_custom = engine_name in _get_custom_engines()
    if is_custom:
        return engine_name.title()
    return engine_name.upper()


def _render_advanced_config(disabled: bool) -> None:
    with st.expander("Advanced Configuration"):
        st.text_input(
            "Base URL (Optional)",
            key="temp_api_base_url",
            disabled=disabled,
        )


def _render_api_key_form(disabled: bool) -> None:
    api_key = app_state.temp_api_key if app_state.temp_api_key is not None else ""
    if not api_key:
        return

    with st.container(border=True):
        st.text_input("Name this key", key="temp_api_name", disabled=disabled)

        _key_input_column, fetch_button_column = st.columns([7, 3])
        with fetch_button_column:
            st.markdown("<div class='spacer-28'></div>", unsafe_allow_html=True)
            st.button(
                "Fetch Available Models",
                on_click=_queue_fetch_models_task,
                disabled=disabled,
            )

        fetched_models = (
            app_state.fetched_provider_models
            if app_state.fetched_provider_models is not None
            else []
        )
        has_fetched_models = len(fetched_models) > 0
        default_options = ["Other / Enter Manually..."]
        dropdown_options = (
            [*fetched_models, *default_options]
            if has_fetched_models
            else default_options
        )

        selected_model = st.selectbox(
            "Select Model",
            options=dropdown_options,
            key="temp_api_model_dropdown",
            disabled=disabled,
        )

        is_manual_entry = selected_model == "Other / Enter Manually..."
        if is_manual_entry:
            st.text_input(
                "Model Name (Required)",
                placeholder="e.g. gpt-4o",
                key="temp_api_model_manual",
                disabled=disabled,
                help="Enter the exact model name. This is strictly case-sensitive!",
            )

        _render_advanced_config(disabled)

        st.button(
            "Add Custom Key",
            on_click=_queue_add_key_task,
            disabled=disabled,
            type="primary",
        )


def _render_remove_custom_button(chosen_engine: str, disabled: bool) -> None:
    remove_clicked = st.button("Remove", key=f"del_{chosen_engine}", disabled=disabled)
    if remove_clicked:
        _remove_custom_engine_from_state(str(chosen_engine))


def _render_engine_selector(state: ConfigState, disabled: bool) -> str:
    builtin = _get_builtin_engines()
    custom = _get_custom_engines()
    engine_choices = list(builtin) + list(custom)

    if not engine_choices:
        show_error(
            "There is no default API key, please add one in the config/.env file!"
        )
        return ""

    current_engine = str(state.global_chosen_engine)
    if current_engine not in engine_choices:
        current_engine = engine_choices[0]

    col1, col2 = st.columns([8, 2])

    with col1:
        chosen_engine = st.selectbox(
            "Select AI",
            options=engine_choices,
            index=engine_choices.index(current_engine),
            disabled=disabled,
            format_func=_format_engine_name,
        )
        pass
    with col2:
        st.markdown("<div class='spacer-32'></div>", unsafe_allow_html=True)
        if chosen_engine in custom:
            _render_remove_custom_button(str(chosen_engine), disabled)
    return str(chosen_engine)


def _initialize_temp_state_keys() -> None:
    defaults: Mapping[str, object] = {
        "temp_api_key": "",
        "temp_api_name": "",
        "connection_error_message": "",
        "fetched_provider_models": [],
    }

    for key, default_value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = default_value


def _render_form_fields(
    state: ConfigState,
    *,
    disabled: bool,
) -> tuple[float, str, str, DeltaGenerator]:
    """Renders setting fields."""
    st.markdown("### AI Config")
    content = fetch_overview_content().model_dump()
    settings_text = cast("dict[str, str]", content.get("settings", {}))
    st.markdown(settings_text.get("active_execution_target_desc", ""))
    _initialize_temp_state_keys()

    st.text_input(
        "API Provider Secret Key",
        type="password",
        key="temp_api_key",
        disabled=disabled,
    )

    _render_api_key_form(disabled)

    api_form_placeholder = st.empty()

    chosen_engine = _render_engine_selector(state, disabled)

    engine_config = cast(
        "dict[str, object]",
        (app_state.engine_config if app_state.engine_config is not None else {}),
    )
    unsupported_engines = cast(
        "list[str]", engine_config.get("unsupported_temperature_engines", [])
    )
    supports_temp = chosen_engine not in unsupported_engines

    if not supports_temp:
        st.info(
            "Temperature setting is deprecated and disabled for Anthropic-based models."
        )

    st.markdown(
        "<style>div[data-testid='stSliderTickBar'] "
        "{ display: none !important; }</style>",
        unsafe_allow_html=True,
    )

    temperature = st.slider(
        "LLM Temperature",
        min_value=0.0,
        max_value=1.0,
        value=float(state.llm_temperature),
        step=0.05,
        disabled=disabled or not supports_temp,
    )

    generator_prompt = st.text_area(
        "Generation Prompt",
        value=str(state.generator_system_prompt),
        height=150,
        disabled=disabled,
    )

    return (temperature, generator_prompt, chosen_engine, api_form_placeholder)


@with_graceful_error_handling
def _handle_save_action(
    configuration_state: ConfigState,
    temperature: float,
    generator_prompt: str,
    chosen_engine: str,
) -> None:
    """Saves settings."""
    configuration_payload = configuration_state.model_copy(
        update={
            "llm_temperature": temperature,
            "generator_system_prompt": generator_prompt,
            "global_chosen_engine": chosen_engine,
        }
    )

    is_saved = commit_runtime_update(configuration_payload)
    if not is_saved:
        st.session_state.pending_error = "Network failure while saving settings."
        st.rerun()
        return

    fetched_state = fetch_active_settings()
    if not fetched_state:
        st.session_state.pending_error = "Failed to synchronize with backend."
        st.rerun()
        return

    app_state.local_config_state = fetched_state
    app_state.global_chosen_engine = chosen_engine
    st.session_state.pending_toast = "Settings Saved!"
    st.rerun()


@with_graceful_error_handling
def _handle_reset_action() -> None:
    """Resets settings to defaults."""
    is_reset = reset_settings()
    if not is_reset:
        st.session_state.pending_error = "Network failure while resetting settings."
        st.rerun()
        return

    if "local_config_state" in st.session_state:
        del app_state.local_config_state

    st.session_state.pending_toast = "Default settings restored!"
    st.rerun()


def _render_action_buttons(
    configuration_state: ConfigState,
    temperature: float,
    generator_prompt: str,
    chosen_engine: str,
    *,
    disabled: bool,
) -> None:
    """Renders save and reset buttons."""
    st.markdown("<div class='spacer-32'></div>", unsafe_allow_html=True)

    col1, col2 = st.columns(2)

    save_settings_button_was_clicked = col1.button(
        "Save Settings",
        type="primary",
        width="stretch",
        disabled=disabled,
    )
    if save_settings_button_was_clicked:
        _handle_save_action(
            configuration_state,
            temperature,
            generator_prompt,
            chosen_engine,
        )

    reset_settings_button_was_clicked = col2.button(
        "Reset Default Settings",
        type="secondary",
        width="stretch",
        disabled=disabled,
    )
    if reset_settings_button_was_clicked:
        _handle_reset_action()


def _perform_file_extraction_task() -> None:
    with st.spinner("Extracting questions..."):
        reset_id = (
            app_state.uploader_reset_key
            if app_state.uploader_reset_key is not None
            else 0
        )
        uploader_key = f"custom_template_file_{reset_id}"
        uploaded_file = st.session_state.get(uploader_key)

        if not uploaded_file:
            st.session_state.pending_error = "No file found to extract from."
            return

        file_bytes = uploaded_file.getvalue()
        filename = uploaded_file.name
        active_model = (
            app_state.global_chosen_engine
            if app_state.global_chosen_engine is not None
            else "gemini"
        )

        questions = extract_template_questions(file_bytes, filename, str(active_model))

        if not questions:
            st.session_state.pending_error = (
                "Failed to extract questions from the document."
            )
            return

        formatted_questions = [_create_table_row(text=q) for q in questions]

        existing = st.session_state.get("resolved_custom_template_questions")
        if not existing:
            existing = st.session_state.get("pending_custom_template_questions")

        if existing and isinstance(existing, list):
            new_questions = list(existing)
            new_questions.extend(formatted_questions)
            st.session_state.pending_custom_template_questions = new_questions
        else:
            st.session_state.pending_custom_template_questions = formatted_questions


def _execute_background_tasks(placeholders: Mapping[str, DeltaGenerator]) -> None:
    task_id = app_state.active_background_task
    if not task_id:
        return

    task_routers_map = {
        "extract": _perform_file_extraction_task,
        "fetch_models": perform_fetch_models_task,
        "add_key": perform_add_key_task,
    }

    task_execution_function = task_routers_map.get(task_id)
    if not task_execution_function:
        return

    placeholder = placeholders.get(task_id, st.empty())

    with placeholder.container():
        task_execution_function()

    app_state.active_background_task = None
    st.rerun()


def _show_notifications() -> None:
    if st.session_state.pop("clear_api_form", False):
        app_state.temp_api_key = ""
        app_state.temp_api_name = ""
        app_state.temp_api_model_manual = ""
        app_state.temp_api_base_url = ""

    pass


def render_settings_view(*, disabled: bool) -> None:
    """Renders the settings page."""
    if "local_config_state" not in st.session_state:
        _initialize_local_state()

    if "local_config_state" not in st.session_state:
        return

    _show_notifications()

    configuration_state = app_state.local_config_state
    assert configuration_state is not None
    (
        temperature,
        generator_prompt,
        chosen_engine,
        api_form_placeholder,
    ) = _render_form_fields(configuration_state, disabled=disabled)

    extraction_placeholder = _render_custom_templates_section(disabled=disabled)

    _render_action_buttons(
        configuration_state=configuration_state,
        temperature=temperature,
        generator_prompt=generator_prompt,
        chosen_engine=chosen_engine,
        disabled=disabled,
    )

    _execute_background_tasks(
        {
            "extract": extraction_placeholder,
            "fetch_models": api_form_placeholder,
            "add_key": api_form_placeholder,
        }
    )


def _create_table_row(
    text: str = "Example Question",
    is_section: bool = False,
    default_answer: str | None = None,
    context_hint: str | None = None,
) -> dict[str, str | None]:
    return {
        "type": "Section" if is_section else "Question",
        "text": text,
        "default_answer": default_answer,
        "context": context_hint,
    }


@with_graceful_error_handling
def _on_extract_clicked(name: str, desc: str) -> None:
    app_state.active_background_task = "extract"
    st.session_state.pending_custom_template_name = name
    st.session_state.pending_custom_template_desc = desc


@with_graceful_error_handling
def _on_build_scratch_clicked(name: str, desc: str) -> None:
    st.session_state.pending_custom_template_name = name
    st.session_state.pending_custom_template_desc = desc
    st.session_state.pending_custom_template_questions = [_create_table_row()]


@with_graceful_error_handling
def _on_load_template_clicked(template_name: str) -> None:
    template_data = fetch_template_data(template_name)
    if not template_data:
        st.session_state.pending_error = f"Failed to fetch {template_name}"
        return

    reset_id = (
        app_state.uploader_reset_key if app_state.uploader_reset_key is not None else 0
    )
    st.session_state[f"custom_template_name_input_{reset_id}"] = template_name

    template_description = str(template_data.description)
    st.session_state[f"custom_template_desc_input_{reset_id}"] = template_description

    st.session_state.pending_custom_template_name = template_name
    st.session_state.pending_custom_template_desc = template_description

    loaded_questions = []
    questions_list = template_data.questions
    for question_item in questions_list:
        default_answer = question_item.default_answer
        context_hint = question_item.context

        loaded_questions.append(
            _create_table_row(
                text=str(question_item.text),
                is_section=question_item.is_section,
                default_answer=str(default_answer) if default_answer else None,
                context_hint=str(context_hint) if context_hint else None,
            )
        )

    if not loaded_questions:
        loaded_questions = [_create_table_row()]

    st.session_state.pending_custom_template_questions = loaded_questions


def _trigger_creation(
    questions_payload: Sequence[Mapping[str, str | bool | None]],
) -> None:
    name = st.session_state.pending_custom_template_name
    desc = st.session_state.pending_custom_template_desc
    author = app_state.global_author_name

    is_created = create_custom_template(name, questions_payload, desc, author)

    if not is_created:
        st.session_state.pending_error = (
            "Failed to save template. It might already exist."
        )
        return

    upper_name = name.upper()
    st.session_state.pending_toast = f"Template '{upper_name}' saved successfully!"

    increment_uploader_reset()

    st.session_state.pop("pending_custom_template_questions", None)
    st.session_state.pop("resolved_custom_template_questions", None)
    st.session_state.pop("pending_custom_template_name", None)
    st.session_state.pop("pending_custom_template_desc", None)
    st.session_state.pop("custom_template_name_input", None)
    st.session_state.pop("custom_template_desc_input", None)
    st.rerun()


@with_graceful_error_handling
def _save_from_visual(updated_data: Sequence[Mapping[str, str | None]]) -> None:
    final_payload: list[dict[str, str | bool | None]] = []

    for row_data in updated_data:
        question_payload: dict[str, str | bool | None] = {
            "text": str(row_data.get("text") or ""),
            "is_section": row_data.get("type") == "Section",
            "default_answer": str(row_data.get("default_answer") or ""),
            "context": str(row_data.get("context") or ""),
        }
        final_payload.append(question_payload)

    _trigger_creation(final_payload)


def _render_pending_questions_form(disabled: bool) -> None:
    st.markdown("### Review & Edit Questions")

    updated_table_data = st.data_editor(
        st.session_state.pending_custom_template_questions,
        column_config={
            "type": st.column_config.SelectboxColumn(
                "Type", options=["Question", "Section"]
            ),
            "text": st.column_config.TextColumn("Text / Header"),
            "default_answer": st.column_config.TextColumn("Default Answer"),
            "context": st.column_config.TextColumn("Context"),
        },
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        disabled=disabled,
        key="custom_template_data_editor",
    )

    st.session_state.resolved_custom_template_questions = updated_table_data

    if st.button("Save Custom Template", disabled=disabled, type="primary"):
        _save_from_visual(updated_table_data)


def _render_custom_templates_section(*, disabled: bool) -> DeltaGenerator:
    st.markdown("---")
    st.header("Custom Form Templates")
    content = fetch_overview_content().model_dump()
    settings_text = cast("dict[str, str]", content.get("settings", {}))
    st.markdown(settings_text.get("custom_templates_desc", ""))

    reset_id = (
        app_state.uploader_reset_key if app_state.uploader_reset_key is not None else 0
    )
    template_name = st.text_input(
        "Template Name (e.g. DMP, MY_FORM)",
        key=f"custom_template_name_input_{reset_id}",
        disabled=disabled,
    )
    template_desc = st.text_area(
        "Description (optional)",
        key=f"custom_template_desc_input_{reset_id}",
        disabled=disabled,
    )
    reset_id = (
        app_state.uploader_reset_key if app_state.uploader_reset_key is not None else 0
    )
    uploaded_file = st.file_uploader(
        "Upload template document",
        type=get_supported_extensions(),
        key=f"custom_template_file_{reset_id}",
        disabled=disabled,
    )

    disabling_conditions = (
        disabled,
        not uploaded_file,
        not template_name.strip(),
    )
    btn_disabled = any(disabling_conditions)

    col1, col2 = st.columns(2)
    with col1:
        st.button(
            "Analyze & Extract Questions",
            type="primary",
            disabled=btn_disabled,
            on_click=_on_extract_clicked,
            args=(template_name.strip(), template_desc.strip()),
            width="stretch",
        )
    with col2:
        st.button(
            "Build from Scratch",
            disabled=not template_name.strip() or disabled,
            on_click=_on_build_scratch_clicked,
            args=(template_name.strip(), template_desc.strip()),
            width="stretch",
        )

    extraction_placeholder = st.empty()

    has_pending_questions = "pending_custom_template_questions" in st.session_state
    if has_pending_questions:
        _render_pending_questions_form(disabled)

    st.markdown("---")
    st.markdown("##### Edit Existing Custom Template")
    existing_templates = fetch_server_templates()
    custom_templates = [
        template_key
        for template_key, template_val in existing_templates.items()
        if template_val.is_custom
    ]

    if custom_templates:
        col3, col4 = st.columns([3, 1])
        with col3:
            selected_edit_template = st.selectbox(
                "Select custom template to edit",
                options=["", *custom_templates],
                disabled=disabled,
                label_visibility="collapsed",
            )
        with col4:
            st.button(
                "Load Template",
                disabled=disabled or not selected_edit_template,
                on_click=_on_load_template_clicked,
                args=(selected_edit_template,),
                width="stretch",
                type="primary",
            )
    else:
        st.info("No custom templates available to edit.")

    return extraction_placeholder
