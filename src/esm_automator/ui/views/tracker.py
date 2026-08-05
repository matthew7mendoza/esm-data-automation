"""
Tracker placeholder UI.

Landing page for tracking new experiments.
"""

from __future__ import annotations

import streamlit as st

from src.esm_automator.ui.state import app_state

__all__ = ["render_tracker_view"]


def render_tracker_view(*, disabled: bool) -> None:
    """Renders the onboarding hub."""
    _ = disabled
    back_button_clicked = st.button("Back to Overview", key="tracker_back_button")
    if back_button_clicked:
        app_state.selected_template = "OVERVIEW"
        st.rerun()

    st.title("Automated Tracker Initialization")
    st.markdown(
        """
        The ESM Tracker CLI automatically analyzes your scientific data files
        and extracts metadata while remaining completely model-agnostic.
        """
    )

    st.markdown("### Setup Instructions")
    st.markdown("Open your terminal and install the tool using either conda or pip:")
    st.code(
        "conda install -c conda-forge esm-tracker\n"
        "# OR\n"
        "python -m pip install --user esm-tracker",
        language="bash",
    )

    st.markdown("### Execution Command")
    st.markdown("Navigate to your data directory and run the tracker:")
    st.code("esm-tracker . --publish", language="bash")

    st.markdown(
        """
        Once `esm-tracker` finishes scanning your NetCDF or Zarr files, it will
        automatically push a `project_summary.yaml` payload to the backend. You
        can then use the **Process Existing Manual Documents** tool from the
        Overview page to synthesize your Data Management Plan.
        """
    )
