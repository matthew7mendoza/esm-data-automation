"""
Database schema definitions.

Defines the structure of the database tables using SQLModel.
"""

import uuid
from datetime import UTC, datetime
from typing import Final

from sqlmodel import Field, Relationship, SQLModel

from src.esm_automator.core.config import get_system_templates
from src.esm_automator.core.models import TaskStatus

__all__: Final[list[str]] = ["ApiToken", "FormTemplate", "Task", "TemplateQuestion"]


class FormTemplate(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    description: str | None = None
    author: str | None = Field(default=None, index=True)
    questions: list["TemplateQuestion"] = Relationship(
        back_populates="template", cascade_delete=True
    )

    @property
    def is_custom(self) -> bool:
        return self.name.upper() not in get_system_templates()


class TemplateQuestion(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    text: str = Field(max_length=500)
    default_answer: str | None = Field(default=None, max_length=500)
    is_section: bool = Field(default=False)
    context: str | None = Field(default=None)
    sort_order: int = Field(default=0)
    template_id: int = Field(foreign_key="formtemplate.id", ondelete="CASCADE")
    template: FormTemplate = Relationship(back_populates="questions")


class Task(SQLModel, table=True):
    task_id: uuid.UUID = Field(primary_key=True)
    status: TaskStatus = Field(default=TaskStatus.PENDING, index=True)
    custom_name: str | None = Field(default=None)
    author: str | None = Field(default=None, index=True)
    target_document: str | None = Field(default=None)
    detail: str | None = Field(default=None)


class ApiToken(SQLModel, table=True):
    token_string: str = Field(primary_key=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    is_active: bool = Field(default=True)
