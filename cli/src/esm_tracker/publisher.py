import logging
from pathlib import Path
from typing import Any, Final

import requests
import yaml
from pydantic import BaseModel, ConfigDict

from esm_tracker.scanner import FileMetadata, scan_directory

logger: Final[logging.Logger] = logging.getLogger(__name__)


class ProjectSummaryPayload(BaseModel):
    model_config = ConfigDict(frozen=True)
    project_unique_identifier: str
    is_force_update: bool
    datasets: list[FileMetadata]


def build_markdown(extracted: dict[str, str], missing: list[str]) -> str:
    document_blocks = ["# Final Extracted Document\n\n"]
    for question, answer in extracted.items():
        document_blocks.append(f"### {question}\n{answer}\n\n")

    for missing_question in missing:
        if missing_question not in extracted:
            document_blocks.append(f"### {missing_question}\n*No answer provided*\n\n")

    return "".join(document_blocks)


def write_yaml_locally(output_path: Path, payload: ProjectSummaryPayload) -> bool:
    logger.info(f"Writing project summary to local file: {output_path}")
    try:
        with open(output_path, mode="w", encoding="utf-8") as file_handle:
            yaml.dump(
                payload.model_dump(),
                file_handle,
                sort_keys=False,
                default_flow_style=False,
            )
        logger.info("Successfully wrote YAML file.")
        return True
    except PermissionError as permission_error:
        logger.error(f"Permission denied writing to {output_path}: {permission_error}")
        return False
    except OSError as os_error:
        logger.error(f"Failed to write local YAML file: {os_error}")
        return False


def create_project_summary_yaml(
    target_directory: Path,
    project_identifier: str,
    extracted_datasets: list[FileMetadata],
    is_force_update: bool = False,
) -> tuple[dict[str, str | bool | list[FileMetadata]] | None, Path | None, bool]:
    payload = ProjectSummaryPayload(
        project_unique_identifier=project_identifier,
        is_force_update=is_force_update,
        datasets=extracted_datasets,
    )

    output_yaml_path: Path = target_directory / "project_summary.yaml"

    write_success: bool = write_yaml_locally(
        output_path=output_yaml_path,
        payload=payload,
    )

    if not write_success:
        logger.error("Failed to write project summary data file locally.")
        return None, None, False

    return payload.model_dump(), output_yaml_path, True


def _prepare_request_kwargs(
    form_data: dict[str, str],
    files_payload: list[tuple[str, tuple[str, bytes, str]]] | None,
    timeout: int,
    request_headers: dict[str, str],
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "headers": request_headers,
        "timeout": timeout,
    }
    if not files_payload:
        kwargs["json"] = form_data
        return kwargs

    kwargs["data"] = form_data
    kwargs["files"] = files_payload
    return kwargs


def _post_to_api(
    api_endpoint: str,
    form_data: dict[str, str],
    files_payload: list[tuple[str, tuple[str, bytes, str]]] | None = None,
    timeout: int = 30,
) -> requests.Response | None:
    kwargs = _prepare_request_kwargs(form_data, files_payload, timeout, {})

    try:
        return requests.post(api_endpoint, **kwargs)
    except (
        requests.exceptions.ConnectionError,
        requests.exceptions.Timeout,
    ) as network_error:
        logger.error(
            f"Network transport fault while contacting generator: {network_error}",
            exc_info=True,
        )
        return None
    except requests.exceptions.RequestException as general_network_error:
        logger.error(f"General network error during request: {general_network_error}")
        return None


def _read_file_bytes(file_path: Path) -> bytes | None:
    try:
        return file_path.read_bytes()
    except OSError as read_error:
        logger.error(f"Could not read file {file_path}: {read_error}")
        return None


def _build_publish_files_payload(
    output_yaml_path: Path, prompt_file_path: Path | None
) -> list[tuple[str, tuple[str, bytes, str]]] | None:

    yaml_bytes: bytes | None = _read_file_bytes(output_yaml_path)
    if yaml_bytes is None:
        return None

    files_payload: list[tuple[str, tuple[str, bytes, str]]] = [
        ("files", (output_yaml_path.name, yaml_bytes, "application/x-yaml"))
    ]

    if not prompt_file_path or not prompt_file_path.exists():
        return files_payload

    prompt_bytes: bytes | None = _read_file_bytes(prompt_file_path)
    if prompt_bytes is not None:
        files_payload.append(
            ("files", ("custom_instructions.txt", prompt_bytes, "text/plain"))
        )

    return files_payload


def publish_to_api(
    api_endpoint: str,
    dashboard_endpoint: str,
    payload: dict[str, str | bool | list[FileMetadata]],
    output_yaml_path: Path,
    prompt_file_path: Path | None = None,
    model_provider: str = "gemini",
    target_document: str = "DMP",
) -> bool:
    logger.info(f"Attempting to publish payload to API endpoint: {api_endpoint}")

    project_payload = ProjectSummaryPayload(
        project_unique_identifier=str(payload.get("project_unique_identifier", "")),
        is_force_update=bool(payload.get("is_force_update", False)),
        datasets=list(payload.get("datasets", [])),  # type: ignore
    )

    write_success: bool = write_yaml_locally(
        output_path=output_yaml_path, payload=project_payload
    )
    if not write_success:
        logger.error("Cannot publish to API because local file creation failed.")
        return False

    logger.info("Local file ready. Preparing network request.")

    files_payload = _build_publish_files_payload(output_yaml_path, prompt_file_path)
    if files_payload is None:
        return False

    experiment_name: str = str(payload.get("experiment_name", "Published Run"))
    form_data: dict[str, str] = {
        "target_doc": target_document,
        "model_provider": model_provider,
        "custom_name": experiment_name,
    }

    logger.info("Executing POST request to backend API...")
    response = _post_to_api(
        api_endpoint=api_endpoint,
        form_data=form_data,
        files_payload=files_payload,
        timeout=30,
    )

    if response is None:
        return False

    if response.status_code not in (200, 202):
        logger.error(
            f"Backend rejected payload. Status: {response.status_code}. "
            f"Response: {response.text}"
        )
        return False

    logger.info(f"Publish successful. HTTP Status: {response.status_code}")

    task_id: str = str(response.json().get("task_id", "unknown"))
    logger.info(
        f"Task successfully registered on server. Task ID: {task_id}\n"
        f"View your live automated document at: {dashboard_endpoint}/?task_id={task_id}"
    )
    return True


def update_api_settings(
    api_endpoint: str,
    api_key: str,
    provider_type: str,
    key_name: str,
) -> bool:
    base_endpoint = api_endpoint.split("/api/", maxsplit=1)[0]
    settings_endpoint: str = f"{base_endpoint}/api/settings"
    logger.info(f"Sending API configuration update to {settings_endpoint}...")

    payload: dict[str, str] = {
        "api_key_input": api_key,
        "recognized_provider": provider_type,
        "custom_key_name": key_name,
    }

    try:
        response: requests.Response = requests.patch(
            settings_endpoint, json=payload, timeout=10
        )
    except requests.exceptions.RequestException as network_error:
        logger.error(f"Network error while configuring API settings: {network_error}")
        return False

    if response.status_code != 200:
        logger.error(f"Update failed. HTTP {response.status_code}: {response.text}")
        return False

    logger.info(f"Successfully registered custom API key '{key_name}' on backend.")
    return True


def _write_generation_output_markdown(
    target_directory: Path,
    target_document: str,
    extracted_answers: dict[str, str],
    missing_information: list[str],
) -> bool:
    output_markdown_path = target_directory / f"{target_document}_output.md"

    final_content = build_markdown(
        extracted=extracted_answers,
        missing=missing_information,
    )

    try:
        with open(output_markdown_path, "w", encoding="utf-8") as output_file_handle:
            output_file_handle.write(final_content)
        logger.info(f"Generation successful! Output written to {output_markdown_path}")
        return True
    except OSError as write_error:
        logger.error(f"Error writing output file: {write_error}")
        return False


def generate_from_api(
    api_endpoint: str,
    target_directory: Path,
    include_pattern: str,
    exclude_pattern: str,
    target_document: str = "DMP",
) -> bool:
    logger.info(f"Generating {target_document} via API {api_endpoint}...")

    extracted_datasets = scan_directory(
        target_directory=target_directory,
        include_pattern=include_pattern,
        exclude_pattern=exclude_pattern,
    )

    if not extracted_datasets:
        logger.error(f"No NetCDF (.nc) or Zarr data found in {target_directory}.")
        return False

    _payload_dict, output_yaml_path, success = create_project_summary_yaml(
        target_directory=target_directory,
        project_identifier="temp_generate",
        extracted_datasets=extracted_datasets,
    )

    if not success or output_yaml_path is None:
        return False

    yaml_bytes = _read_file_bytes(output_yaml_path)
    if yaml_bytes is None:
        return False

    files_payload = [
        ("files", (output_yaml_path.name, yaml_bytes, "application/x-yaml"))
    ]

    form_data = {
        "target_doc": target_document,
        "model_provider": "gemini",
    }

    response = _post_to_api(
        api_endpoint=api_endpoint,
        form_data=form_data,
        files_payload=files_payload,
        timeout=180,
    )

    if not response or response.status_code != 200:
        status_code = response.status_code if response else "Unknown"
        text = response.text if response else "No response"
        logger.error(f"Backend rejected generation request. HTTP {status_code}: {text}")
        return False

    return _parse_generation_network_response(
        response, target_directory, target_document
    )


def _parse_generation_network_response(
    response: requests.Response,
    target_directory: Path,
    target_document: str,
) -> bool:
    try:
        response_json = response.json()
    except requests.exceptions.JSONDecodeError as json_decode_error:
        logger.error(f"Error processing generation JSON response: {json_decode_error}")
        return False

    report = response_json.get("report", {})
    extracted_answers = report.get("extracted_answers", {})
    missing_information = report.get("missing_information", [])

    return _write_generation_output_markdown(
        target_directory=target_directory,
        target_document=target_document,
        extracted_answers=extracted_answers,
        missing_information=missing_information,
    )
