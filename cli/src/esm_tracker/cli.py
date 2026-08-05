import argparse
import enum
import json
import logging
import os
import sys
import uuid
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict

from esm_tracker.output import set_json_mode
from esm_tracker.publisher import create_project_summary_yaml, publish_to_api
from esm_tracker.scanner import FileMetadata, is_valid_directory, scan_directory

logger: Final[logging.Logger] = logging.getLogger("esm_tracker")

UNKNOWN_PROJECT_ID: Final[str] = "unknown_project"


class ExitCode(enum.IntEnum):
    SUCCESS = 0
    GENERAL_FAILURE = 1
    NO_DATA_FOUND = 10
    FILE_SYSTEM_ERROR = 40
    NETWORK_ERROR = 30
    INVALID_ARGUMENTS = 50


class CliConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    target_directory: Path
    publish: bool = False
    exclude: str = ""
    force_update: bool = False
    json_mode: bool = False


def configure_logging(json_mode_enabled: bool = False) -> None:
    log_output_stream = sys.stderr if json_mode_enabled else sys.stdout
    log_severity_level = logging.WARNING if json_mode_enabled else logging.INFO
    logging.basicConfig(
        level=log_severity_level,
        format="[%(asctime)s] %(levelname)s - %(module)s:%(lineno)d - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=log_output_stream,
    )


def setup_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="esm-tracker")
    parser.add_argument("target_directory", type=str)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--exclude", type=str, default="")
    parser.add_argument("--force-update", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def extract_project_identifier(target_directory: Path) -> str:
    esm_directory = target_directory / ".esm"
    hidden_identifier_file = esm_directory / ".esm_tracker_id.json"

    if not hidden_identifier_file.exists():
        new_project_id: str = f"project_{uuid.uuid4().hex[:8]}"
        logger.info(f"Generating new project identifier: {new_project_id}")
        try:
            esm_directory.mkdir(parents=True, exist_ok=True)
            payload = {"project_unique_identifier": new_project_id}
            hidden_identifier_file.write_text(json.dumps(payload), encoding="utf-8")
            return new_project_id
        except OSError as os_error:
            logger.warning(f"Failed to save new project ID: {os_error}")
            return UNKNOWN_PROJECT_ID

    try:
        file_content = hidden_identifier_file.read_text(encoding="utf-8")
        parsed_json: dict[str, str] = json.loads(file_content)
        return parsed_json.get("project_unique_identifier", UNKNOWN_PROJECT_ID)
    except OSError as operating_system_error:
        logger.warning(f"OS error reading project identifier: {operating_system_error}")
        return UNKNOWN_PROJECT_ID
    except json.JSONDecodeError as json_parsing_error:
        logger.warning(
            f"JSON parsing error reading project identifier: {json_parsing_error}"
        )
        return UNKNOWN_PROJECT_ID


def _publish_tracking_results(
    project_summary_payload: dict[str, str | bool | list[FileMetadata]],
    output_yaml_path: Path,
) -> ExitCode:
    api_endpoint = os.environ.get(
        "ESM_TRACKER_API_URL", "http://localhost:8000/api/cli/publish"
    )
    dashboard_endpoint = os.environ.get(
        "ESM_TRACKER_DASHBOARD_URL", "http://localhost:8501"
    )

    publish_success = publish_to_api(
        api_endpoint=api_endpoint,
        dashboard_endpoint=dashboard_endpoint,
        payload=project_summary_payload,
        output_yaml_path=output_yaml_path,
    )

    if not publish_success:
        logger.error("Publishing workflow to the backend failed.")
        return ExitCode.NETWORK_ERROR

    project_identifier = project_summary_payload.get("project_unique_identifier", "")
    print(
        f"Success! Review and generate your compliance documents here: "
        f"{dashboard_endpoint}/?task_id={project_identifier}"
    )
    return ExitCode.SUCCESS


def _handle_project_summary(
    config: CliConfig,
    extracted_datasets: list[FileMetadata],
) -> ExitCode:
    project_identifier = extract_project_identifier(config.target_directory)

    payload_dict, output_path, success = create_project_summary_yaml(
        target_directory=config.target_directory,
        project_identifier=project_identifier,
        is_force_update=config.force_update,
        extracted_datasets=extracted_datasets,
    )

    if not success:
        return ExitCode.FILE_SYSTEM_ERROR

    if payload_dict is None or output_path is None:
        return ExitCode.GENERAL_FAILURE

    if not config.publish:
        logger.info(f"Success! Data file generated at {output_path}")
        return ExitCode.SUCCESS

    return _publish_tracking_results(payload_dict, output_path)


def execute_tracking_workflow(config: CliConfig) -> ExitCode:
    if not is_valid_directory(config.target_directory):
        return ExitCode.FILE_SYSTEM_ERROR

    logger.info(f"Scanning directory: {config.target_directory}")

    try:
        extracted_datasets = scan_directory(
            target_directory=config.target_directory,
            include_pattern="*",
            exclude_pattern=config.exclude,
        )
    except OSError as operating_system_error:
        logger.error(
            f"Operating system error during directory scan: {operating_system_error}"
        )
        return ExitCode.FILE_SYSTEM_ERROR
    except ValueError as value_error:
        logger.error(f"Data validation error during directory scan: {value_error}")
        return ExitCode.GENERAL_FAILURE
    except RuntimeError as unexpected_error:
        logger.error(f"Scanner encountered an unexpected error: {unexpected_error}")
        return ExitCode.GENERAL_FAILURE

    if not extracted_datasets:
        logger.error(
            f"No NetCDF or Zarr scientific data found in {config.target_directory}."
        )
        return ExitCode.NO_DATA_FOUND

    return _handle_project_summary(
        config,
        extracted_datasets,
    )


def main() -> None:
    parser = setup_argument_parser()
    parsed_arguments = parser.parse_args()

    config = CliConfig(
        target_directory=Path(parsed_arguments.target_directory).resolve(),
        publish=parsed_arguments.publish,
        exclude=parsed_arguments.exclude,
        force_update=parsed_arguments.force_update,
        json_mode=parsed_arguments.json,
    )

    set_json_mode(config.json_mode)
    configure_logging(json_mode_enabled=config.json_mode)

    exit_code = execute_tracking_workflow(config=config)
    sys.exit(exit_code.value)


if __name__ == "__main__":
    main()
