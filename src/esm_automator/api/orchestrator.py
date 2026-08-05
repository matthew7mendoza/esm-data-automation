"""
Manages background AI tasks.

This file runs slow tasks in the background so the UI doesn't freeze. It reads files,
calls the AI service, and saves the results.

Key components use composition to combine services instead of inheritance. Endpoints
instantiate and use these services directly.

Key Functions:
- get_process_pool: Manages worker threads for background tasks.
- _extract_context_cpu_worker: Extracts text from uploaded files.
- run_heavy_processing: Sets up the extraction pipeline and runs it.
- execute_synchronous_generation: Runs generation directly instead of in the background.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import shutil
import uuid
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Final

from fastapi import HTTPException

from src.esm_automator.core.config import (
    PipelineSettings,
    read_prompts_yaml,
    settings_engine,
)
from src.esm_automator.core.db_models import Task
from src.esm_automator.core.document import extract_text, get_supported_extensions
from src.esm_automator.core.generator import DocumentGenerator
from src.esm_automator.core.models import (
    AgentConfigurationError,
    AgentExecutionError,
    ExtractionReport,
    TaskId,
    TaskStatus,
    TemplateQuestionConfig,
    TemplateQuestionsExtraction,
)
from src.esm_automator.core.providers import get_provider
from src.esm_automator.core.services import (
    finalize_heavy_processing,
    initialize_task_and_questions,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sqlalchemy.ext.asyncio import AsyncSession

logger: Final[logging.Logger] = logging.getLogger(__name__)


@cache
def get_process_pool() -> ProcessPoolExecutor:
    max_bg = settings_engine.get_current().max_background_workers
    return ProcessPoolExecutor(max_workers=max_bg)


def _extract_context_cpu_worker(staging_path_str: str) -> str:
    worker_path = Path(staging_path_str)

    supported_extensions = get_supported_extensions()

    valid_workspace_files = [
        workspace_file
        for workspace_file in worker_path.iterdir()
        if workspace_file.is_file()
        and workspace_file.suffix.lower() in supported_extensions
    ]

    if not valid_workspace_files:
        raise ValueError("No text could be scanned!")

    return "\n\n".join(
        f"--- SOURCE CONTENT ASSET: {file_path.name} ---\n{extract_text(file_path)}"
        for file_path in valid_workspace_files
    )


class ExtractionPipeline:
    def __init__(
        self,
        task_id: TaskId,
        target_doc: str,
        model_provider: str,
        staging_path: Path,
        active_config: PipelineSettings | None = None,
        existing_answers: str | None = None,
    ) -> None:
        self.task_id = task_id
        self.target_doc = target_doc
        self.model_provider = model_provider
        self.staging_path = staging_path
        self.active_config = active_config or settings_engine.get_current()
        self.existing_answers = existing_answers
        self.provider_instance = get_provider(
            name=self.model_provider, active_config=self.active_config
        )

    async def _extract_unified_context(self) -> tuple[str, str | None]:
        try:
            loop = asyncio.get_running_loop()
            uploads_path = self.staging_path / "uploads"
            extraction_future = loop.run_in_executor(
                get_process_pool(), _extract_context_cpu_worker, str(uploads_path)
            )
            timeout_seconds = self.active_config.extraction_timeout_seconds
            final_unified_context = await asyncio.wait_for(
                extraction_future, timeout=timeout_seconds
            )
            return final_unified_context, None
        except TimeoutError:
            error_detail = (
                "Document extraction timed out due to complex or corrupted PDF."
            )
            logger.error(error_detail, exc_info=True)
            return "", error_detail
        except (ValueError, OSError) as read_fault:
            error_detail = f"Extraction failure: {read_fault}"
            logger.error(error_detail, exc_info=True)
            return "", error_detail

    async def _run_extraction_thread(
        self,
        generator: DocumentGenerator,
        target_questions: Sequence[TemplateQuestionConfig],
        context: str,
    ) -> ExtractionReport:
        try:
            return await asyncio.to_thread(
                generator.execute_extraction, target_questions, context
            )
        except (ValueError, RuntimeError) as generation_error:
            raise AgentExecutionError(
                f"LLM generation failed: {generation_error}"
            ) from generation_error
        except Exception as api_error:
            raise AgentExecutionError(
                f"LLM API or network failure: {api_error}"
            ) from api_error

    async def perform_document_extraction(
        self, target_questions: Sequence[TemplateQuestionConfig]
    ) -> tuple[ExtractionReport | None, str, str | None]:
        if not target_questions:
            error_detail: str | None = "No fields found for data blueprint"
            logger.error(
                f"Processing failed to application domain fault: {error_detail}",
                exc_info=True,
            )
            return None, "", error_detail

        final_unified_context, error_detail = await self._extract_unified_context()
        if error_detail:
            return None, "", error_detail

        report: ExtractionReport | None = None
        try:
            final_instructions = await DocumentGenerator.build_final_instructions_async(
                self.active_config, self.staging_path, self.existing_answers
            )
            generator = DocumentGenerator(
                provider=self.provider_instance, instructions=final_instructions
            )
            report = await self._run_extraction_thread(
                generator, target_questions, final_unified_context
            )
        except (
            ValueError,
            OSError,
            AgentConfigurationError,
            AgentExecutionError,
        ) as fault:
            error_detail = str(fault)
            logger.error(f"Processing fault: {error_detail}", exc_info=True)
        except (RuntimeError, TypeError) as fault:
            error_detail = f"Unexpected failure: {fault}"
            logger.error(f"Processing fault: {error_detail}", exc_info=True)
        except Exception as unknown_fault:
            error_detail = f"Unhandled API or system error: {unknown_fault}"
            logger.error(error_detail, exc_info=True)

        return report, final_unified_context, error_detail

    async def run(self) -> None:
        target_questions = await initialize_task_and_questions(
            self.task_id, self.target_doc
        )
        if target_questions is None:
            return

        (
            report,
            final_unified_context,
            error_detail,
        ) = await self.perform_document_extraction(target_questions)

        uploads_path = self.staging_path / "uploads"
        if uploads_path.exists():
            archive_path = self.staging_path / "original_uploads"
            try:
                await asyncio.to_thread(
                    shutil.make_archive, str(archive_path), "zip", str(uploads_path)
                )
                await asyncio.to_thread(shutil.rmtree, uploads_path)
            except OSError as io_error:
                logger.error(
                    f"Failed to zip and cleanup uploads: {io_error}", exc_info=True
                )

        await finalize_heavy_processing(
            self.task_id, report, final_unified_context, error_detail, self.staging_path
        )


async def run_heavy_processing(
    *,
    task_id: TaskId,
    target_doc: str,
    model_provider: str,
    staging_path: Path,
    active_config: PipelineSettings | None = None,
    existing_answers: str | None = None,
) -> None:
    pipeline = ExtractionPipeline(
        task_id=task_id,
        target_doc=target_doc,
        model_provider=model_provider,
        staging_path=staging_path,
        active_config=active_config,
        existing_answers=existing_answers,
    )
    await pipeline.run()


async def execute_form_extraction(
    source_text_content: str,
    model_provider: str,
    active_config: PipelineSettings | None = None,
) -> Sequence[str]:
    provider_instance = get_provider(name=model_provider, active_config=active_config)

    yaml_config = read_prompts_yaml()
    prompt_text = yaml_config.EXTRACTION_PROMPT_TEMPLATE.format(
        document=source_text_content
    )

    try:
        validated_schema_data = await asyncio.to_thread(
            provider_instance.generate_structured,
            prompt=prompt_text,
            system_instruction=yaml_config.EXTRACTION_SYSTEM_INSTRUCTION,
            response_schema=TemplateQuestionsExtraction,
        )
        return validated_schema_data.questions
    except (ValueError, RuntimeError) as fault:
        logger.error(f"Failed to extract questions: {fault}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="LLM failed to extract correctly formatted questions.",
        ) from fault
    except Exception as api_fault:
        logger.error(
            f"API or unexpected error during question extraction: {api_fault}",
            exc_info=True,
        )
        raise HTTPException(
            status_code=500,
            detail=f"An unexpected error occurred during extraction: {api_fault}",
        ) from api_fault


async def execute_synchronous_generation(
    session: AsyncSession,
    task_id: str,
    target_doc: str,
    model_provider: str,
    staging_path: Path,
    active_config: PipelineSettings | None = None,
    existing_answers: str | None = None,
) -> Mapping[str, object]:
    await run_heavy_processing(
        task_id=TaskId(uuid.UUID(task_id)),
        target_doc=target_doc.upper(),
        model_provider=model_provider,
        staging_path=staging_path,
        active_config=active_config,
        existing_answers=existing_answers,
    )

    task_record = await session.get(Task, task_id)
    if not task_record:
        raise ValueError("Task missing after generation")

    if task_record.status == TaskStatus.FAILED:
        raise RuntimeError(task_record.detail)

    report_data: Mapping[str, object] = {}
    report_file = staging_path / "report.json"

    def _read_report() -> Mapping[str, object]:
        with contextlib.suppress(OSError, json.JSONDecodeError):
            return dict(json.loads(report_file.read_text(encoding="utf-8")))
        return {}

    report_data = await asyncio.to_thread(_read_report)

    return {
        "status": "SUCCESS",
        "report": report_data,
    }
