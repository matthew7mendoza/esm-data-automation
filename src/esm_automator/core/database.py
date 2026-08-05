"""
Database connection and session management.

Sets up the database connection and provides sessions for executing queries.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.esm_automator.core.config import read_templates_yaml, settings_engine
from src.esm_automator.core.db_models import FormTemplate, TemplateQuestion
from src.esm_automator.core.models import TemplateConfig, TemplateName

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Mapping

    from sqlalchemy.engine.interfaces import DBAPIConnection
    from sqlalchemy.pool import ConnectionPoolEntry

__all__ = [
    "add_single_template",
    "async_engine",
    "async_session_creator",
    "get_db_session",
    "init_db_tables",
    "seed_data_from_yaml",
]

logger: Final[logging.Logger] = logging.getLogger(__name__)

DATABASE_URL: Final[str] = settings_engine.database_endpoint

async_engine: AsyncEngine = create_async_engine(
    DATABASE_URL,
    echo=False,
    future=True,
    pool_pre_ping=True,
)


@event.listens_for(async_engine.sync_engine, "connect")
def set_sqlite_pragma(
    dbapi_connection: DBAPIConnection, _connection_record: ConnectionPoolEntry
) -> None:
    if "sqlite" not in DATABASE_URL:
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


async_session_creator: async_sessionmaker[AsyncSession] = async_sessionmaker(
    async_engine, class_=AsyncSession, expire_on_commit=False
)


async def init_db_tables() -> None:
    async with async_engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_creator() as session:
        yield session


async def add_single_template(
    session: AsyncSession, name: TemplateName, contents: TemplateConfig
) -> None:
    template_upper = name.upper()
    result = await session.exec(
        select(FormTemplate).where(FormTemplate.name == template_upper)
    )

    existing_template = result.one_or_none()
    if existing_template:
        logger.info(f"Synchronizing existing template: {template_upper}")
        await session.delete(existing_template)
        await session.flush()
    else:
        logger.info(f"Adding form layout: {template_upper}")

    description_text = contents.description.strip() if contents.description else None
    db_questions = []

    for index, question_data in enumerate(contents.questions):
        is_section = bool(question_data.section)
        text = question_data.section if is_section else question_data.question
        db_questions.append(
            TemplateQuestion(
                text=text,
                default_answer=question_data.default_answer,
                is_section=is_section,
                context=question_data.context,
                sort_order=index,
            )
        )

    db_template = FormTemplate(
        name=template_upper, description=description_text, questions=db_questions
    )
    session.add(db_template)


async def _seed_templates(
    session: AsyncSession, templates: Mapping[str, TemplateConfig]
) -> None:
    for name, contents in templates.items():
        await add_single_template(session, TemplateName(name), contents)
    await session.commit()


async def seed_data_from_yaml() -> None:
    logger.info("Starting database tables...")
    await init_db_tables()

    raw_config = read_templates_yaml()
    if not raw_config.DOCUMENT_TEMPLATES:
        logger.info("No templates found to seed.")
        return

    async with async_session_creator() as session:
        await _seed_templates(session, raw_config.DOCUMENT_TEMPLATES)

    logger.info("Database seeding completed successfully!")
