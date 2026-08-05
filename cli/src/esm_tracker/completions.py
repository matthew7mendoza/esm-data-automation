"""
Shell tab-completion script generator for esm-tracker CLI.

Generates bash and zsh completion scripts by introspecting the argparse
parser structure at runtime so new flags are automatically included.
"""

from __future__ import annotations

import argparse
from typing import Any


def _collect_option_strings(parser: argparse.ArgumentParser) -> list[str]:
    """Extract all option strings (flags) from a single argument parser."""
    flags_list: list[str] = []
    for action in parser._actions:
        flags_list.extend(action.option_strings)
    return flags_list


def _find_subparsers_action(
    parser: argparse.ArgumentParser,
) -> argparse._SubParsersAction[Any] | None:
    """Locate the SubParsersAction in a parser, if present."""
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def _extract_subcommands_and_flags(
    parser: argparse.ArgumentParser,
) -> dict[str, list[str]]:
    """
    Walk the parser tree and return a mapping of subcommand names to their
    option strings, plus a ``__global__`` key for root-level flags.
    """
    subcommands_dictionary: dict[str, list[str]] = {}

    subparsers_action = _find_subparsers_action(parser)
    if subparsers_action is not None:
        for name, subparser in subparsers_action.choices.items():
            subcommands_dictionary[name] = _collect_option_strings(subparser)

    global_flags: list[str] = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            continue
        global_flags.extend(action.option_strings)

    subcommands_dictionary["__global__"] = global_flags
    return subcommands_dictionary


def _build_bash_subcommand_cases(
    subcommand_names: list[str],
    structure: dict[str, list[str]],
    global_flags: list[str],
) -> list[str]:
    """Build the bash case-statement entries for each subcommand."""
    lines: list[str] = []
    for subcommand_name in subcommand_names:
        all_flags = structure[subcommand_name] + global_flags
        flags_string = " ".join(all_flags)
        lines.append(f"        {subcommand_name})")
        lines.append(
            f'            COMPREPLY=($(compgen -W "{flags_string}" -- "$cur"))'
        )
        lines.append("            ;;")
    return lines


def generate_bash_completion(parser: argparse.ArgumentParser) -> str:
    """Generate a bash completion script from the argparse parser structure."""
    structure = _extract_subcommands_and_flags(parser)
    subcommand_names = [
        subcommand_key for subcommand_key in structure if subcommand_key != "__global__"
    ]
    global_flags = structure.get("__global__", [])

    all_top_level = subcommand_names + global_flags
    subcommand_case_pattern = "|".join(subcommand_names)

    lines: list[str] = [
        "# Bash completion for esm-tracker",
        "# Generated automatically from argparse structure.",
        "# Install:",
        "#   esm-tracker completions bash "
        "> ~/.local/share/bash-completion/completions/esm-tracker",
        "",
        "_esm_tracker_completions() {",
        "    local cur prev subcommand",
        "    COMPREPLY=()",
        '    cur="${COMP_WORDS[COMP_CWORD]}"',
        '    prev="${COMP_WORDS[COMP_CWORD-1]}"',
        "",
        "    # Locate the subcommand in the current input",
        '    subcommand=""',
        '    for word in "${COMP_WORDS[@]}"; do',
        '        case "$word" in',
        f"            {subcommand_case_pattern})",
        '                subcommand="$word"',
        "                break",
        "                ;;",
        "        esac",
        "    done",
        "",
        "    # No subcommand yet — complete subcommands and global flags",
        '    if [[ -z "$subcommand" ]]; then',
        f'        COMPREPLY=($(compgen -W "{" ".join(all_top_level)}" -- "$cur"))',
        "        return 0",
        "    fi",
        "",
        "    # Complete flags for the active subcommand",
        '    case "$subcommand" in',
    ]

    case_entries = _build_bash_subcommand_cases(
        subcommand_names, structure, global_flags
    )
    lines.extend(case_entries)

    lines.extend(
        [
            "    esac",
            "",
            "    return 0",
            "}",
            "",
            "complete -F _esm_tracker_completions esm-tracker",
            "",
        ]
    )

    return "\n".join(lines)


def _build_zsh_subcommand_cases(
    subcommand_names: list[str],
    structure: dict[str, list[str]],
    global_flags: list[str],
) -> list[str]:
    """Build the zsh case-statement entries for each subcommand."""
    lines: list[str] = []
    for subcommand_name in subcommand_names:
        all_flags = structure[subcommand_name] + global_flags
        zsh_flags = " ".join(f'"{flag}"' for flag in all_flags)
        lines.append(f"        {subcommand_name})")
        lines.append(f"            _arguments {zsh_flags}")
        lines.append("            ;;")
    return lines


def generate_zsh_completion(parser: argparse.ArgumentParser) -> str:
    """Generate a zsh completion script from the argparse parser structure."""
    structure = _extract_subcommands_and_flags(parser)
    subcommand_names = [
        subcommand_key for subcommand_key in structure if subcommand_key != "__global__"
    ]
    global_flags = structure.get("__global__", [])

    lines: list[str] = [
        "#compdef esm-tracker",
        "# Zsh completion for esm-tracker",
        "# Generated automatically from argparse structure.",
        '# Install: esm-tracker completions zsh > "${fpath[1]}/_esm-tracker"',
        "",
        "_esm_tracker() {",
        "    local -a subcommands",
        "",
        f"    subcommands=({' '.join(subcommand_names)})",
        "",
        "    _arguments -C \\",
        '        "1:subcommand:(${subcommands[*]})" \\',
        '        "*::arg:->args"',
        "",
        '    case "$words[1]" in',
    ]

    case_entries = _build_zsh_subcommand_cases(
        subcommand_names, structure, global_flags
    )
    lines.extend(case_entries)

    lines.extend(
        [
            "    esac",
            "}",
            "",
            '_esm_tracker "$@"',
            "",
        ]
    )

    return "\n".join(lines)
