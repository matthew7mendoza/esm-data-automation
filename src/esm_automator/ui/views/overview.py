"""
Landing page UI.

Builds the welcome screen with a summary and a quick start button.
"""

from __future__ import annotations

import streamlit as st

from src.esm_automator.ui import client
from src.esm_automator.ui.state import app_state

__all__ = ["render_overview_view"]


def render_overview_view(*, disabled: bool) -> None:
    """Renders the landing page."""

    content = client.fetch_overview_content()
    overview_text = content.overview

    main_title = overview_text.main_title or "ESM Data Automation Pipeline"
    main_description = (overview_text.main_description or "").strip()

    st.markdown(
        f"""
        <div class="overview-header-container">
            <h1 class="overview-main-title">
                {main_title}
            </h1>
            <p class="overview-main-description">
                {main_description}
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    automate_forms = st.button(
        "Click here to get started",
        key="button_automate_forms",
        type="primary",
        disabled=disabled,
        use_container_width=True,
    )
    if automate_forms:
        app_state.selected_template = "README"
        st.rerun()

    st.markdown(
        "<hr class='overview-divider'>",
        unsafe_allow_html=True,
    )
