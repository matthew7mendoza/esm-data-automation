"""
Main FastAPI routes and server endpoints.

This file receives all HTTP requests from the UI (such as starting a task, fetching
history, and downloading files) and routes them to the appropriate logic. The endpoints
instantiate and use services directly, favoring composition over inheritance.

Key Classes:
- GenerationPayload: Data structure for a new generation request.

Key Functions:
- get_task_or_404: Retrieves a task or returns a 404 error.
- _build_task_response: Constructs a response with task status and report data.
- generate_document_async: Starts a new background AI generation task.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse

from src.esm_automator.api.orchestrator import (
    execute_form_extraction,
    execute_synchronous_generation,
    get_process_pool,
    run_heavy_processing,
)
from src.esm_automator.api.uploads import extract_text_from_upload, setup_and_stage_task
from src.esm_automator.api.validation import (
    discover_provider_connection,
    validate_provider_connection,
)
from src.esm_automator.core.config import (
    PipelineSettings,
    read_ui_content_yaml,
    settings_engine,
)
from src.esm_automator.core.database import (
    get_db_session,
    init_db_tables,
    seed_data_from_yaml,
)
from src.esm_automator.core.db_models import (
    FormTemplate,
    Task,
)
from src.esm_automator.core.document import (
    get_supported_extensions as core_get_supported_extensions,
)
from src.esm_automator.core.models import (
    ConnectionDiscoveryPayload,
    ConnectionDiscoveryResult,
    ConnectionTestPayload,
    ConnectionTestResult,
    EngineConfigResponse,
    StatusMessageResponse,
    TaskId,
    TaskRenameRequest,
    TaskReportUpdateRequest,
    TaskStatus,
    TaskStatusResponse,
    TemplateCreateRequest,
    TemplateDetailResponse,
    TemplateQuestionData,
    TemplateRenameRequest,
    TemplateSummaryResponse,
)
from src.esm_automator.core.providers.registry import get_active_providers, get_provider
from src.esm_automator.core.services import (
    create_template_transaction,
    delete_task_transaction,
    delete_template_transaction,
    get_all_tasks,
    get_all_templates,
    get_template_by_name,
    rename_task_transaction,
    rename_template_transaction,
    update_task_report_transaction,
)

__all__: Final[Sequence[str]] = ["app"]

from src.esm_automator.core.services import (
    build_task_export,
    get_archive_path,
    init_storage,
    read_source_context,
    read_task_report,
)

if TYPE_CHECKING:
    from pathlib import Path

    from sqlmodel.ext.asyncio.session import AsyncSession

logger: Final[logging.Logger] = logging.getLogger(__name__)


@dataclass(frozen=True)
class GenerationPayload:
    target_doc: str = Form(...)
    model_provider: str = Form(settings_engine.main_provider)
    custom_name: str | None = Form(None)
    author: str | None = Form(None)
    existing_answers: str | None = Form(None)
    task_id: str | None = Form(None)
    files: Sequence[UploadFile] = File(...)


async def _build_task_response(
    task_record: Task,
    include_context: bool = False,
    include_report: bool = True,
) -> TaskStatusResponse:
    report_data = None
    if include_report:
        raw_report = await read_task_report(str(task_record.task_id))
        if raw_report:
            with contextlib.suppress(json.JSONDecodeError):
                report_data = json.loads(raw_report)

    source_context_data = None
    if include_context:
        source_context_data = await read_source_context(str(task_record.task_id))

    return TaskStatusResponse(
        task_id=task_record.task_id,
        status=task_record.status,
        custom_name=task_record.custom_name,
        author=task_record.author,
        target_document=task_record.target_document,
        report=report_data,
        detail=task_record.detail,
        source_context=source_context_data,
    )


async def get_task_or_404(
    task_id: TaskId, session: AsyncSession = Depends(get_db_session)
) -> Task:
    task_record: Task | None = await session.get(Task, task_id)
    if not task_record:
        raise HTTPException(status_code=404, detail="The requested job does not exist.")
    return task_record


async def get_existing_template(
    name: str, session: AsyncSession = Depends(get_db_session)
) -> FormTemplate:
    existing = await get_template_by_name(session, name)

    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found."
        )
    return existing


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    await init_storage()
    await init_db_tables()
    await seed_data_from_yaml()
    yield
    get_process_pool().shutdown(wait=True)


app = FastAPI(title="ESM Data Automation API", description="backend", lifespan=lifespan)

api_router = APIRouter(prefix="/api")


@api_router.get("/templates", response_model=Sequence[TemplateSummaryResponse])
async def get_templates(
    session: AsyncSession = Depends(get_db_session),
) -> Sequence[TemplateSummaryResponse]:
    templates = await get_all_templates(session)
    return [
        TemplateSummaryResponse(
            name=template_record.name,
            description=template_record.description or "",
            author=template_record.author or "",
            is_custom=template_record.is_custom,
        )
        for template_record in templates
    ]


@api_router.get(
    "/templates/{template_name:path}", response_model=TemplateDetailResponse
)
async def get_template(
    template_name: str, session: AsyncSession = Depends(get_db_session)
) -> TemplateDetailResponse:
    template_record = await get_template_by_name(
        session, template_name, load_questions=True
    )

    if not template_record:
        raise HTTPException(status_code=404, detail="Template not found")

    questions_data = [
        TemplateQuestionData(
            text=question_item.text,
            is_section=question_item.is_section,
            default_answer=question_item.default_answer,
            context=question_item.context,
            sort_order=question_item.sort_order,
        )
        for question_item in template_record.questions
    ]
    return TemplateDetailResponse(
        name=template_record.name,
        description=template_record.description,
        author=template_record.author,
        is_custom=template_record.is_custom,
        questions=questions_data,
    )


async def _prepare_and_stage(
    payload: GenerationPayload, session: AsyncSession
) -> tuple[TaskId, Path]:
    return await setup_and_stage_task(
        session,
        payload.files,
        payload.custom_name,
        payload.target_doc,
        payload.author,
        payload.task_id,
    )


@api_router.post("/tasks/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate_document_async(
    background_tasks: BackgroundTasks,
    payload: GenerationPayload = Depends(),
    session: AsyncSession = Depends(get_db_session),
) -> Mapping[str, object]:
    task_id, task_staging_path = await _prepare_and_stage(payload, session)

    background_tasks.add_task(
        run_heavy_processing,
        task_id=task_id,
        target_doc=payload.target_doc.upper(),
        model_provider=payload.model_provider,
        staging_path=task_staging_path,
        existing_answers=payload.existing_answers,
    )
    return {"task_id": task_id, "status": TaskStatus.PENDING}


@api_router.post("/cli/generate", status_code=status.HTTP_200_OK)
async def cli_generate_document_sync(
    payload: GenerationPayload = Depends(),
    session: AsyncSession = Depends(get_db_session),
) -> Mapping[str, object]:
    task_id, task_staging_path = await _prepare_and_stage(payload, session)

    try:
        return await execute_synchronous_generation(
            session=session,
            task_id=str(task_id),
            target_doc=payload.target_doc,
            model_provider=payload.model_provider,
            staging_path=task_staging_path,
            existing_answers=payload.existing_answers,
        )
    except (ValueError, RuntimeError) as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@api_router.get("/tasks/{task_id}", response_model=TaskStatusResponse)
async def get_task_status(
    task_record: Task = Depends(get_task_or_404),
) -> TaskStatusResponse:
    return await _build_task_response(task_record=task_record, include_context=True)


@api_router.delete("/tasks/{task_id}")
async def delete_task(
    task_id: TaskId,
    task_record: Task = Depends(get_task_or_404),
    session: AsyncSession = Depends(get_db_session),
) -> Mapping[str, str]:
    await delete_task_transaction(session, task_record)
    return {"status": "DELETED", "task_id": str(task_id)}


@api_router.patch(
    "/tasks/{task_id}/report",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def update_task_report(
    payload: TaskReportUpdateRequest,
    task_record: Task = Depends(get_task_or_404),
) -> StatusMessageResponse:
    await update_task_report_transaction(task_record, payload)
    return StatusMessageResponse(
        status="SUCCESS", message="Task report successfully updated."
    )


@api_router.patch(
    "/tasks/{task_id}/rename",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def rename_task(
    payload: TaskRenameRequest,
    task_record: Task = Depends(get_task_or_404),
    session: AsyncSession = Depends(get_db_session),
) -> StatusMessageResponse:
    await rename_task_transaction(session, task_record, payload.custom_name)
    return StatusMessageResponse(status="SUCCESS", message="Task renamed successfully.")


@api_router.post(
    "/templates",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_custom_template(
    payload: TemplateCreateRequest, session: AsyncSession = Depends(get_db_session)
) -> StatusMessageResponse:
    template_name_upper = await create_template_transaction(session, payload)
    return StatusMessageResponse(
        status="SUCCESS",
        message=f"Template '{template_name_upper}' successfully registered!",
    )


@api_router.delete(
    "/templates/{name:path}",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def delete_template(
    name: str,
    template_record: FormTemplate = Depends(get_existing_template),
    session: AsyncSession = Depends(get_db_session),
) -> StatusMessageResponse:

    await delete_template_transaction(session, template_record)
    return StatusMessageResponse(
        status="SUCCESS", message=f"Template {name} deleted successfully."
    )


@api_router.patch(
    "/templates/{name:path}",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def rename_template(
    name: str,
    payload: TemplateRenameRequest,
    template_record: FormTemplate = Depends(get_existing_template),
    session: AsyncSession = Depends(get_db_session),
) -> StatusMessageResponse:

    template_name_upper = await rename_template_transaction(
        session, template_record, payload.new_name
    )
    return StatusMessageResponse(
        status="SUCCESS",
        message=f"Template {name} renamed to {template_name_upper} successfully.",
    )


@api_router.post(
    "/templates/extract",
    response_model=Sequence[str],
    status_code=status.HTTP_200_OK,
)
async def extract_template_questions(
    file: UploadFile = File(...),
    model_provider: str = Form(settings_engine.main_provider),
) -> Sequence[str]:
    source_text_content = await extract_text_from_upload(file)
    return await execute_form_extraction(source_text_content, model_provider)


@api_router.get("/tasks", response_model=Sequence[TaskStatusResponse])
async def list_all_tasks(
    session: AsyncSession = Depends(get_db_session),
) -> Sequence[TaskStatusResponse]:
    tasks_list = await get_all_tasks(session)

    tasks = [
        _build_task_response(task_record=task_record, include_report=False)
        for task_record in tasks_list
    ]
    return list(await asyncio.gather(*tasks))


@api_router.get("/settings")
async def get_system_settings() -> Mapping[
    str, str | int | float | bool | None | Mapping[str, str]
]:
    return settings_engine.get_current().model_dump(
        exclude={"api_key_input", "custom_api_keys"}
    )


@api_router.patch(
    "/settings",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def update_system_settings(payload: PipelineSettings) -> StatusMessageResponse:
    settings_engine.update_runtime(payload.model_dump(exclude_unset=True))
    return StatusMessageResponse(status="SUCCESS", message="System parameters updated.")


@api_router.post(
    "/settings/reset",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def reset_system_settings() -> StatusMessageResponse:
    settings_engine.reset_to_factory_defaults()
    return StatusMessageResponse(status="SUCCESS", message="Factory settings restored.")


@api_router.post(
    "/settings/test-connection",
    response_model=ConnectionTestResult,
    status_code=status.HTTP_200_OK,
)
async def test_api_connection(
    payload: ConnectionTestPayload,
) -> ConnectionTestResult:
    return await validate_provider_connection(payload)


@api_router.post(
    "/settings/discover-connection",
    response_model=ConnectionDiscoveryResult,
    status_code=status.HTTP_200_OK,
)
async def discover_api_connection(
    payload: ConnectionDiscoveryPayload,
) -> ConnectionDiscoveryResult:
    return await discover_provider_connection(payload)


@api_router.get("/tasks/{task_id}/download-original")
async def download_original_files(
    task_record: Task = Depends(get_task_or_404),
) -> FileResponse:
    archive_path = get_archive_path(str(task_record.task_id))
    if not archive_path.exists():
        raise HTTPException(
            status_code=404, detail="Original files no longer available."
        )
    return FileResponse(
        path=archive_path,
        media_type="application/zip",
        filename=f"{task_record.task_id}_original_uploads.zip",
    )


@api_router.get("/config/extensions")
async def get_supported_extensions() -> Sequence[str]:
    return [
        file_extension.lstrip(".") for file_extension in core_get_supported_extensions()
    ]


@api_router.get("/tasks/{task_id}/export/{format_type}")
async def export_task(
    format_type: str,
    task_record: Task = Depends(get_task_or_404),
) -> Response:
    title = task_record.custom_name or task_record.target_document or "Report"

    try:
        content, media_type, filename = await build_task_export(
            task_id=str(task_record.task_id), format_type=format_type, title=title
        )
    except ValueError as format_error:
        raise HTTPException(status_code=400, detail=str(format_error)) from format_error

    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api_router.get("/config/engines", response_model=EngineConfigResponse)
async def get_available_engines() -> EngineConfigResponse:

    main_provider = settings_engine.main_provider.lower()
    base_engines = list(get_active_providers())

    custom_engines = [
        engine
        for engine in settings_engine.custom_key_providers
        if engine.strip() and engine not in base_engines
    ]

    supports_temperature = True
    unsupported_engines: list[str] = []

    try:
        main_prov_instance = get_provider(main_provider)
        supports_temperature = main_prov_instance.supports_temperature
    except (ValueError, KeyError, ImportError):
        pass

    for engine_name in base_engines + custom_engines:
        try:
            prov_instance = get_provider(engine_name)
            if not prov_instance.supports_temperature:
                unsupported_engines.append(engine_name)
        except (ValueError, KeyError, ImportError):
            pass

    return EngineConfigResponse(
        builtin_engines=base_engines,
        custom_engines=custom_engines,
        main_llm=main_provider,
        main_llm_supports_temperature=supports_temperature,
        unsupported_temperature_engines=unsupported_engines,
    )


@api_router.delete(
    "/config/engines/{engine_name:path}",
    response_model=StatusMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def delete_custom_engine(engine_name: str) -> StatusMessageResponse:
    settings_engine.remove_custom_engine(engine_name)
    return StatusMessageResponse(
        status="SUCCESS", message=f"Engine {engine_name} successfully deleted."
    )


@api_router.get(
    "/content/overview", response_model=dict, status_code=status.HTTP_200_OK
)
async def get_overview_content() -> dict[str, object]:
    return read_ui_content_yaml().model_dump()


app.include_router(api_router)
