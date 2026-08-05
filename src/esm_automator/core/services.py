"""
Core application logic and data storage.

Manages tasks, templates, and document generation using composed services.
The DatabaseService is instantiated here to handle database operations,
following composition over inheritance.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Final, cast

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from src.esm_automator.core.config import STORAGE_DIR
from src.esm_automator.core.database import async_session_creator
from src.esm_automator.core.db_models import FormTemplate, Task, TemplateQuestion
from src.esm_automator.core.document import build_docx, build_json, build_markdown
from src.esm_automator.core.models import (
    ExtractionReport,
    TaskId,
    TaskReportUpdateRequest,
    TaskStatus,
    TemplateCreateRequest,
    TemplateQuestionConfig,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from sqlalchemy.orm.attributes import QueryableAttribute
    from sqlmodel.ext.asyncio.session import AsyncSession

logger: Final[logging.Logger] = logging.getLogger(__name__)

MIME_TYPES: Final[dict[str, str]] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "markdown": "text/markdown; charset=utf-8",
    "json": "application/json",
}

FILE_EXTENSIONS: Final[dict[str, str]] = {
    "docx": "docx",
    "markdown": "md",
    "json": "json",
}


class DocumentBuilderStrategy:
    @staticmethod
    def export_docx(
        extracted: Mapping[str, str], missing: Sequence[str], title: str
    ) -> bytes:
        return build_docx(extracted, missing, title=title)

    @staticmethod
    def export_md(
        extracted: Mapping[str, str], missing: Sequence[str], _title: str
    ) -> bytes:
        return build_markdown(extracted, missing).encode("utf-8")

    @staticmethod
    def export_json(
        extracted: Mapping[str, str], missing: Sequence[str], title: str
    ) -> bytes:
        return build_json(extracted, missing, title).encode("utf-8")


EXPORT_BUILDERS: Final[
    dict[str, Callable[[Mapping[str, str], Sequence[str], str], bytes]]
] = {
    "docx": DocumentBuilderStrategy.export_docx,
    "markdown": DocumentBuilderStrategy.export_md,
    "json": DocumentBuilderStrategy.export_json,
}


class StorageService:
    def __init__(self, storage_root: Path) -> None:
        self.storage_root = storage_root.resolve()

    def get_staging_path(self, task_id: str) -> Path:
        return self.storage_root / str(task_id)

    def get_report_path(self, task_id: str) -> Path:
        return self.get_staging_path(task_id) / "report.json"

    def get_source_context_path(self, task_id: str) -> Path:
        return self.get_staging_path(task_id) / "source_context.txt"

    def get_archive_path(self, task_id: str) -> Path:
        return self.get_staging_path(task_id) / "original_uploads.zip"

    async def init_storage(self) -> None:
        def _mkdir() -> None:
            self.storage_root.mkdir(mode=0o700, parents=True, exist_ok=True)

        await asyncio.to_thread(_mkdir)

    async def delete_task_directory(self, task_id: str) -> None:
        def _delete() -> None:
            target = self.get_staging_path(task_id)
            if target.exists():
                shutil.rmtree(target)

        await asyncio.to_thread(_delete)

    async def read_task_report(self, task_id: str) -> str | None:
        report_path = self.get_report_path(task_id)

        def _read() -> str | None:
            if not report_path.exists():
                return None
            try:
                return report_path.read_text(encoding="utf-8")
            except OSError:
                return None

        return await asyncio.to_thread(_read)

    async def read_source_context(self, task_id: str) -> str | None:
        context_path = self.get_source_context_path(task_id)

        def _read() -> str | None:
            if not context_path.exists():
                return None
            try:
                return context_path.read_text(encoding="utf-8")
            except OSError:
                return None

        return await asyncio.to_thread(_read)

    async def save_task_upload_stream(
        self, task_id: str, filename: str, file_stream: BinaryIO
    ) -> None:
        uploads_path = self.get_staging_path(task_id) / "uploads"

        def _write_stream() -> None:
            uploads_path.mkdir(parents=True, exist_ok=True)
            file_disk_path = uploads_path / Path(filename).name
            with file_disk_path.open("wb") as buffer:
                shutil.copyfileobj(file_stream, buffer)

        await asyncio.to_thread(_write_stream)


class DatabaseService:
    async def get_template_by_name(
        self, session: AsyncSession, name: str, load_questions: bool = False
    ) -> FormTemplate | None:
        statement = select(FormTemplate).where(FormTemplate.name == name.upper())
        if load_questions:
            statement = statement.options(
                selectinload(
                    cast(
                        "QueryableAttribute[list[TemplateQuestion]]",
                        FormTemplate.questions,
                    )
                )
            )
        result = await session.exec(statement)
        return result.one_or_none()

    async def get_all_templates(self, session: AsyncSession) -> Sequence[FormTemplate]:
        result = await session.exec(select(FormTemplate))
        return list(result.all())

    async def get_all_tasks(self, session: AsyncSession) -> Sequence[Task]:
        result = await session.exec(select(Task).order_by(Task.task_id))  # type: ignore
        return list(result.all())

    async def register_new_task(
        self,
        session: AsyncSession,
        task_id: TaskId,
        custom_name: str | None,
        target_document: str | None,
        author: str | None = None,
    ) -> None:
        try:
            new_task = Task(
                task_id=task_id,
                status=TaskStatus.PENDING,
                custom_name=custom_name,
                author=author,
                target_document=target_document,
            )
            session.add(new_task)
            await session.commit()
        except SQLAlchemyError as db_error:
            logger.error("Database tracking error while performing task", exc_info=True)
            raise RuntimeError(
                "Internal database failure occurred while processing task record."
            ) from db_error

    async def update_existing_task(
        self,
        session: AsyncSession,
        task_id: TaskId,
        custom_name: str | None = None,
        target_document: str | None = None,
        author: str | None = None,
    ) -> None:
        try:
            task_record = await session.get(Task, task_id)
            if not task_record:
                return
            update_data = {
                "status": TaskStatus.PENDING,
                "custom_name": custom_name or task_record.custom_name,
                "author": author or task_record.author,
                "target_document": target_document or task_record.target_document,
            }
            task_record.sqlmodel_update(update_data)
            session.add(task_record)
            await session.commit()
        except SQLAlchemyError as db_error:
            logger.error("Database tracking error while updating task", exc_info=True)
            raise RuntimeError(
                "Internal database failure occurred while updating task record."
            ) from db_error

    async def delete_task_transaction(
        self, session: AsyncSession, task_record: Task, storage_svc: StorageService
    ) -> None:
        await session.delete(task_record)
        await session.commit()
        await storage_svc.delete_task_directory(str(task_record.task_id))

    async def rename_task_transaction(
        self, session: AsyncSession, task_record: Task, new_name: str
    ) -> None:
        task_record.custom_name = new_name
        session.add(task_record)
        await session.commit()

    async def update_task_report_transaction(
        self,
        task_record: Task,
        report_payload: TaskReportUpdateRequest,
        storage_svc: StorageService,
    ) -> None:
        report_dict = report_payload.model_dump()
        staging_path = storage_svc.get_report_path(str(task_record.task_id))

        def _write_report() -> None:
            staging_path.parent.mkdir(parents=True, exist_ok=True)
            staging_path.write_text(json.dumps(report_dict, indent=2), encoding="utf-8")

        await asyncio.to_thread(_write_report)

    async def create_template_transaction(
        self, session: AsyncSession, payload: TemplateCreateRequest
    ) -> str:
        template_name_upper = payload.name.upper()
        existing = await self.get_template_by_name(session, payload.name)
        if existing:
            await session.delete(existing)
            await session.commit()

        database_questions = []
        current_index = 0
        for question_data in payload.questions:
            clean_text = str(question_data.text).strip()
            if not clean_text or clean_text.lower() == "none":
                continue
            clean_default = str(question_data.default_answer or "").strip()
            final_default = (
                clean_default
                if clean_default and clean_default.lower() != "none"
                else None
            )
            clean_context = str(question_data.context or "").strip()
            final_context = (
                clean_context
                if clean_context and clean_context.lower() != "none"
                else None
            )

            database_questions.append(
                TemplateQuestion(
                    text=clean_text,
                    default_answer=final_default,
                    is_section=question_data.is_section,
                    context=final_context,
                    sort_order=current_index,
                )
            )
            current_index += 1

        new_template = FormTemplate(
            name=template_name_upper,
            description=payload.description,
            author=payload.author,
            questions=database_questions,
        )
        session.add(new_template)
        await session.commit()
        return template_name_upper

    async def delete_template_transaction(
        self, session: AsyncSession, template_record: FormTemplate
    ) -> None:
        await session.delete(template_record)
        await session.commit()

    async def rename_template_transaction(
        self, session: AsyncSession, template_record: FormTemplate, new_name: str
    ) -> str:
        template_name_upper = new_name.upper()
        existing = await self.get_template_by_name(session, template_name_upper)
        if existing:
            await session.delete(existing)
            await session.commit()
        template_record.name = template_name_upper
        session.add(template_record)
        await session.commit()
        return template_name_upper


class TaskOrchestrationFacade:
    def __init__(
        self, db_service: DatabaseService, storage_service: StorageService
    ) -> None:
        self.db = db_service
        self.storage = storage_service

    async def initialize_task_and_questions(
        self, task_id: TaskId, target_doc: str
    ) -> Sequence[TemplateQuestionConfig] | None:
        async with async_session_creator() as session:
            task = await session.get(Task, task_id)
            if not task:
                logger.error(
                    f"Aborting worker: tracking ticket context {task_id} not found"
                )
                return None
            task.status = TaskStatus.PROCESSING
            await session.commit()
            statement = (
                select(TemplateQuestion)
                .join(FormTemplate)
                .where(FormTemplate.name == target_doc.upper())
                .order_by(col(TemplateQuestion.sort_order))
            )
            result = await session.exec(statement)
            return [
                TemplateQuestionConfig(
                    question=question.text if not question.is_section else "",
                    section=question.text if question.is_section else "",
                    default_answer=question.default_answer,
                    context=question.context,
                )
                for question in result.all()
            ]

    async def _safe_write_final_status(
        self,
        task_id: TaskId,
        report: ExtractionReport | None,
        context: str,
        error: str | None,
        _staging_path: Path,
    ) -> None:
        async with async_session_creator() as session:
            task = await session.get(Task, task_id)
            if not task:
                logger.error(
                    f"Failed to finalize processing job: "
                    f"tracking ticket {task_id} missing"
                )
                return
            if error:
                task.status = TaskStatus.FAILED
                task.detail = error
            else:
                task.status = TaskStatus.COMPLETED
            await session.commit()

        if error is None:
            report_file = self.storage.get_report_path(str(task_id))
            context_file = self.storage.get_source_context_path(str(task_id))

            def _write_files() -> None:
                report_file.write_text(
                    report.model_dump_json(indent=2) if report else "{}"
                )
                context_file.write_text(context)

            await asyncio.to_thread(_write_files)

    async def finalize_heavy_processing(
        self,
        task_id: TaskId,
        report: ExtractionReport | None,
        final_unified_context: str,
        error_detail: str | None,
        staging_path: Path,
    ) -> None:
        try:
            await self._safe_write_final_status(
                task_id, report, final_unified_context, error_detail, staging_path
            )
        except SQLAlchemyError as db_error:
            logger.error(
                f"Database tracking layer failed to write terminal "
                f"completion status: {db_error}",
                exc_info=True,
            )

    async def build_task_export(
        self, task_id: str, format_type: str, title: str
    ) -> tuple[bytes, str, str]:
        builder_func = EXPORT_BUILDERS.get(format_type)
        if not builder_func:
            raise ValueError(f"Unsupported format: {format_type}")
        raw_report = await self.storage.read_task_report(task_id)
        if not raw_report:
            raise ValueError("Report data not found.")
        try:
            report_data = json.loads(raw_report)
            extracted = report_data.get("extracted_answers", {})
            missing = report_data.get("missing_information", [])
        except json.JSONDecodeError as decode_error:
            raise ValueError(
                f"Failed to decode report: {decode_error}"
            ) from decode_error
        content = builder_func(extracted, missing, title)
        media_type = MIME_TYPES.get(format_type, "application/octet-stream")
        extension = FILE_EXTENSIONS.get(format_type, format_type)
        return content, media_type, f"{title}.{extension}"


STORAGE_ROOT: Final[Path] = Path(
    os.getenv("ESM_STORAGE_ROOT", str(STORAGE_DIR / "runtime_staging"))
).resolve()

storage_service = StorageService(STORAGE_ROOT)
db_service = DatabaseService()
facade = TaskOrchestrationFacade(db_service, storage_service)

# --- Procedural API Facade to prevent fragmentation in routing layer ---


def get_staging_path(task_id: str) -> Path:
    return storage_service.get_staging_path(task_id)


def get_report_path(task_id: str) -> Path:
    return storage_service.get_report_path(task_id)


def get_source_context_path(task_id: str) -> Path:
    return storage_service.get_source_context_path(task_id)


def get_archive_path(task_id: str) -> Path:
    return storage_service.get_archive_path(task_id)


async def init_storage() -> None:
    return await storage_service.init_storage()


async def delete_task_directory(task_id: str) -> None:
    return await storage_service.delete_task_directory(task_id)


async def read_task_report(task_id: str) -> str | None:
    return await storage_service.read_task_report(task_id)


async def read_source_context(task_id: str) -> str | None:
    return await storage_service.read_source_context(task_id)


async def save_task_upload_stream(
    task_id: str, filename: str, file_stream: BinaryIO
) -> None:
    return await storage_service.save_task_upload_stream(task_id, filename, file_stream)


async def initialize_task_and_questions(
    task_id: TaskId, target_doc: str
) -> Sequence[TemplateQuestionConfig] | None:
    return await facade.initialize_task_and_questions(task_id, target_doc)


async def finalize_heavy_processing(
    task_id: TaskId,
    report: ExtractionReport | None,
    final_unified_context: str,
    error_detail: str | None,
    staging_path: Path,
) -> None:
    return await facade.finalize_heavy_processing(
        task_id, report, final_unified_context, error_detail, staging_path
    )


async def build_task_export(
    task_id: str, format_type: str, title: str
) -> tuple[bytes, str, str]:
    return await facade.build_task_export(task_id, format_type, title)


async def register_new_task(
    session: AsyncSession,
    task_id: TaskId,
    custom_name: str | None,
    target_document: str | None,
    author: str | None = None,
) -> None:
    return await db_service.register_new_task(
        session, task_id, custom_name, target_document, author
    )


async def get_template_by_name(
    session: AsyncSession, name: str, load_questions: bool = False
) -> FormTemplate | None:
    return await db_service.get_template_by_name(session, name, load_questions)


async def get_all_templates(session: AsyncSession) -> Sequence[FormTemplate]:
    return await db_service.get_all_templates(session)


async def get_all_tasks(session: AsyncSession) -> Sequence[Task]:
    return await db_service.get_all_tasks(session)


async def update_existing_task(
    session: AsyncSession,
    task_id: TaskId,
    custom_name: str | None = None,
    target_document: str | None = None,
    author: str | None = None,
) -> None:
    return await db_service.update_existing_task(
        session, task_id, custom_name, target_document, author
    )


async def delete_task_transaction(session: AsyncSession, task_record: Task) -> None:
    return await db_service.delete_task_transaction(
        session, task_record, storage_service
    )


async def rename_task_transaction(
    session: AsyncSession, task_record: Task, new_name: str
) -> None:
    return await db_service.rename_task_transaction(session, task_record, new_name)


async def update_task_report_transaction(
    task_record: Task, report_payload: TaskReportUpdateRequest
) -> None:
    return await db_service.update_task_report_transaction(
        task_record, report_payload, storage_service
    )


async def create_template_transaction(
    session: AsyncSession, payload: TemplateCreateRequest
) -> str:
    return await db_service.create_template_transaction(session, payload)


async def delete_template_transaction(
    session: AsyncSession, template_record: FormTemplate
) -> None:
    return await db_service.delete_template_transaction(session, template_record)


async def rename_template_transaction(
    session: AsyncSession, template_record: FormTemplate, new_name: str
) -> str:
    return await db_service.rename_template_transaction(
        session, template_record, new_name
    )
