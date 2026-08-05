"""
Handles file uploads and document extraction for the API.

This file receives uploads from the UI, saves them temporarily, and prepares them for
AI processing. Endpoints instantiate and use services directly to persist uploads, using
composition rather than inheritance.

Key Functions:
- stage_incoming_files_and_register_task: Saves files and registers the task.
- setup_and_stage_task: Prepares the task and staging path for uploads.
- extract_text_from_upload: Extracts text directly from an uploaded file.
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Final

import yaml
from fastapi import HTTPException, UploadFile, status

from src.esm_automator.core.db_models import Task
from src.esm_automator.core.document import extract_text
from src.esm_automator.core.models import TaskId
from src.esm_automator.core.services import (
    delete_task_directory,
    get_staging_path,
    register_new_task,
    save_task_upload_stream,
    update_existing_task,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sqlmodel.ext.asyncio.session import AsyncSession

logger: Final[logging.Logger] = logging.getLogger(__name__)


async def stage_incoming_files_and_register_task(
    session: AsyncSession,
    task_id: TaskId,
    files: Sequence[UploadFile],
    custom_name: str | None,
    target_document: str | None,
    author: str | None = None,
) -> None:
    write_tasks = []
    for uploaded_file in files:
        if not uploaded_file.filename:
            continue
        write_tasks.append(
            save_task_upload_stream(
                str(task_id), uploaded_file.filename, uploaded_file.file
            )
        )

    try:
        await asyncio.gather(*write_tasks)
    except OSError as io_error:
        await delete_task_directory(str(task_id))
        logger.error(
            "Disk write fault encountered during file staging loop", exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Storage IO error while staging files...",
        ) from io_error

    task_record = await session.get(Task, task_id)
    if not task_record:
        try:
            await register_new_task(
                session, task_id, custom_name, target_document, author
            )
        except RuntimeError as registration_error:
            await delete_task_directory(str(task_id))
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=str(registration_error),
            ) from registration_error
        return

    await update_existing_task(session, task_id, custom_name, target_document, author)


async def extract_yaml_metadata(files: Sequence[UploadFile], default_id: str) -> str:
    yaml_file = next(
        (file for file in files if file.filename and file.filename.endswith(".yaml")),
        None,
    )
    if not yaml_file:
        return default_id

    try:
        file_content: bytes = await yaml_file.read()
        await yaml_file.seek(0)
        project_metadata: Mapping[str, object] = yaml.safe_load(file_content) or {}
        return str(project_metadata.get("project_unique_identifier", default_id))
    except yaml.YAMLError as yaml_error:
        logger.error(
            f"Failed to parse YAML file {yaml_file.filename}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid YAML file provided: {yaml_error}",
        ) from yaml_error


async def setup_and_stage_task(
    session: AsyncSession,
    files: Sequence[UploadFile],
    custom_name: str | None,
    target_doc: str,
    author: str | None = None,
    existing_task_id: str | None = None,
) -> tuple[TaskId, Path]:
    if existing_task_id:
        project_identifier: str = existing_task_id
    else:
        project_identifier = str(uuid.uuid4())
        project_identifier = await extract_yaml_metadata(files, project_identifier)

    try:
        task_id = TaskId(uuid.UUID(project_identifier))
    except ValueError:
        logger.warning(
            f"Invalid UUID '{project_identifier}' in metadata, generating a new one."
        )
        task_id = TaskId(uuid.uuid4())

    await stage_incoming_files_and_register_task(
        session=session,
        task_id=task_id,
        files=files,
        custom_name=custom_name,
        target_document=target_doc.upper(),
        author=author,
    )
    return task_id, get_staging_path(str(task_id))


async def extract_text_from_upload(file: UploadFile) -> str:
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file uploaded.")

    file_content = await file.read()

    def _create_temp_file(content: bytes, suffix: str) -> Path:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_out:
            temp_out.write(content)
            return Path(temp_out.name)

    file_suffix = Path(file.filename).suffix
    temporary_file_path = await asyncio.to_thread(
        _create_temp_file, file_content, file_suffix
    )

    try:
        return await asyncio.to_thread(extract_text, temporary_file_path)
    except OSError as io_error:
        raise HTTPException(
            status_code=400, detail=f"Failed to read document IO error: {io_error}"
        ) from io_error
    except (ValueError, Exception) as error:
        raise HTTPException(
            status_code=400, detail=f"Failed to extract document text: {error}"
        ) from error
    finally:

        def _unlink() -> None:
            temporary_file_path.unlink(missing_ok=True)

        await asyncio.to_thread(_unlink)
