"""
Centralized structured output module for esm-tracker CLI.

In JSON mode, emits a single JSON object to stdout per command invocation.
In human mode, this module is a no-op — the existing logger handles output.
"""

import json
import sys


class _OutputConfig:
    json_mode: bool = False


_config = _OutputConfig()


def set_json_mode(enabled: bool) -> None:
    """Enable or disable JSON machine-readable output mode."""
    _config.json_mode = enabled


def is_json_mode() -> bool:
    """Check whether JSON output mode is currently active."""
    return _config.json_mode


def emit_result(data: dict[str, object]) -> None:
    """
    Emit structured JSON output to stdout.

    No-op in human mode — the existing logger handles human-readable output.
    In JSON mode, prints a single JSON object to stdout while logging is
    suppressed on stdout (redirected to stderr at WARNING level).
    """
    if not _config.json_mode:
        return

    json.dump(data, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")
    sys.stdout.flush()
