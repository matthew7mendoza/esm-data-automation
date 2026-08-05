import functools
import logging
from collections.abc import Callable
from typing import cast

import streamlit as st

from src.esm_automator.ui.state import app_state

logger = logging.getLogger(__name__)


def show_error(message: str) -> None:
    """Centralized function to display an error notification."""
    st.toast(message)


def show_success(message: str) -> None:
    """Centralized function to display a success notification."""
    st.toast(message)


def render_global_notifications() -> None:
    """Renders any pending notifications stored in session state."""
    pending_error = st.session_state.pop("pending_error", None)
    if pending_error:
        show_error(str(pending_error))

    pending_toast = st.session_state.pop("pending_toast", None)
    if pending_toast:
        show_success(str(pending_toast))


def with_graceful_error_handling[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Decorator to gracefully catch unhandled UI exceptions via composition."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except Exception as e:
            logger.error(f"UI execution crashed in {func.__name__}: {e}", exc_info=True)
            st.session_state.pending_error = f"System error in {func.__name__}: {e}"
            app_state.active_background_task = None
            app_state.job_running = False
            st.rerun()
            return cast("R", None)

    return wrapper
