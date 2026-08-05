"""
Pydantic models for data validation.

Defines schemas and models used across the application to validate data.
"""

from __future__ import annotations

from enum import StrEnum
from typing import NewType
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

__all__ = [
    "AgentConfigurationError",
    "AgentExecutionError",
    "AnswerPair",
    "ConfigState",
    "ConnectionTestPayload",
    "ConnectionTestResult",
    "CorruptedDocumentError",
    "CustomKeyForm",
    "DocumentExtractionError",
    "ExtractionReport",
    "FileMetadataSchema",
    "FormResponses",
    "FormTemplatesConfig",
    "GlobalAttributesSchema",
    "ItemId",
    "JsonDict",
    "JsonValue",
    "ProjectSummaryPayloadSchema",
    "PromptConfig",
    "SpearAutomationError",
    "StatusMessageResponse",
    "SystemSettingsPayload",
    "TaskId",
    "TaskProfile",
    "TaskRenameRequest",
    "TaskReportUpdateRequest",
    "TaskStatus",
    "TaskStatusResponse",
    "TemplateConfig",
    "TemplateCreateQuestionData",
    "TemplateCreateRequest",
    "TemplateDetailResponse",
    "TemplateName",
    "TemplateQuestionConfig",
    "TemplateQuestionData",
    "TemplateQuestionsExtraction",
    "TemplateRenameRequest",
    "TemplateSummaryResponse",
    "TokenUsageMetricsResponse",
    "VerificationTest",
]


class BatchWorkflowContent(BaseModel):
    title: str = ""
    description: str = ""


class OverviewContent(BaseModel):
    main_title: str = ""
    main_description: str = ""
    batch_workflow: BatchWorkflowContent = Field(default_factory=BatchWorkflowContent)


class SettingsContent(BaseModel):
    active_execution_target_desc: str = ""
    custom_templates_desc: str = ""


class UiContentConfig(BaseModel):
    overview: OverviewContent = Field(default_factory=OverviewContent)
    settings: SettingsContent = Field(default_factory=SettingsContent)


# Custom Type Definitions

TaskId = NewType("TaskId", UUID)
ItemId = NewType("ItemId", UUID)
TemplateName = NewType("TemplateName", str)


class TaskStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    FAILED = "FAILED"
    COMPLETED = "COMPLETED"
    PENDING_REVIEW = "PENDING_REVIEW"


type JsonValue = (
    str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
)
type JsonDict = dict[str, JsonValue]


# Exception Classes (Errors)


class SpearAutomationError(Exception):
    """Base error for anything that goes wrong in the automation pipeline."""

    pass


class DocumentExtractionError(SpearAutomationError):
    """Raised when the AI fails to extract information from a document."""

    pass


class CorruptedDocumentError(DocumentExtractionError):
    """Raised when the uploaded document is completely unreadable or corrupted."""

    pass


class AgentConfigurationError(SpearAutomationError):
    """Raised when the AI agent is set up with missing or invalid settings."""

    pass


class AgentExecutionError(SpearAutomationError):
    """Raised when the AI agent crashes while trying to process a task."""

    pass


class StructuredGenerationUnsupportedError(SpearAutomationError):
    """Raised when an AI provider doesn't support strict JSON output natively."""

    pass


# Application Settings and Configuration


class PromptConfig(BaseModel):
    """The configuration loaded from the project's prompts.yaml."""

    model_config = ConfigDict(frozen=True)
    DEFAULT_LLM_INSTRUCTIONS: str = ""
    YAML_CONTEXT_INSTRUCTIONS: str = ""
    EXTRACTION_PROMPT_TEMPLATE: str = ""
    EXTRACTION_SYSTEM_INSTRUCTION: str = ""
    PROMPT_UPDATE_CONTEXT: str = ""
    PROMPT_USER_OVERRIDES: str = ""
    PROMPT_FINAL_ASSEMBLY: str = ""
    PROMPT_VALIDATION_SYSTEM: str = ""


class FormTemplatesConfig(BaseModel):
    """The form templates loaded from the project's templates.yaml."""

    model_config = ConfigDict(frozen=True)
    DOCUMENT_TEMPLATES: dict[str, TemplateConfig] = Field(default_factory=dict)


class SystemSettingsPayload(BaseModel):
    """The core settings controlled by the user in the UI, like API keys and prompts."""

    model_config = ConfigDict(frozen=True)
    llm_temperature: float = Field(0.2, ge=0.0, le=1.0)
    api_key_input: str = Field("")
    generator_system_prompt: str = Field(...)
    database_endpoint: str = Field(...)


class ConfigState(BaseModel):
    """The complete internal state of the application's configuration at any given
    moment.
    """

    model_config = ConfigDict(frozen=True)
    api_key_input: str = ""
    llm_temperature: float = 0.2
    generator_system_prompt: str = ""
    yaml_system_prompt: str = ""
    database_endpoint: str = ""
    global_chosen_engine: str = ""
    custom_key_name: str = ""
    recognized_provider: str = ""
    custom_key_providers: dict[str, str] = Field(default_factory=dict)
    custom_key_models: dict[str, str] = Field(default_factory=dict)
    custom_key_base_urls: dict[str, str] = Field(default_factory=dict)


class EngineConfigResponse(BaseModel):
    """Details about which AI engines are available and how they are configured."""

    model_config = ConfigDict(frozen=True)
    builtin_engines: list[str] = Field(default_factory=list)
    custom_engines: list[str] = Field(default_factory=list)
    main_llm: str = Field(...)
    main_llm_supports_temperature: bool = Field(True)
    unsupported_temperature_engines: list[str] = Field(default_factory=list)


class CustomKeyForm(BaseModel):
    """The form data submitted when a user adds a new custom API key."""

    model_config = ConfigDict(frozen=True)
    api_key: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    base_url: str = Field(default="")
    provider: str = Field(default="")


# API Connection and Provider Testing


class ConnectionTestPayload(BaseModel):
    """The data sent to verify if a single specific API key and model work."""

    model_config = ConfigDict(frozen=True)
    api_key: str = Field(..., min_length=1)
    provider: str = Field(..., min_length=1)
    base_url: str = Field(default="")
    model_name: str | None = Field(default=None)


class ConnectionTestResult(BaseModel):
    """The result of testing a specific API connection."""

    model_config = ConfigDict(frozen=True)
    success: bool = Field(...)
    error_message: str = Field(default="")
    available_models: list[str] = Field(default_factory=list)


class ConnectionDiscoveryPayload(BaseModel):
    """The data sent to figure out which provider an API key belongs to."""

    model_config = ConfigDict(frozen=True)
    api_key: str = Field(..., min_length=1)
    providers: list[str] = Field(default_factory=list)
    base_url: str = Field(default="")
    model_name: str | None = Field(default=None)


class ConnectionDiscoveryResult(BaseModel):
    """The result of discovering and testing a new API key."""

    model_config = ConfigDict(frozen=True)
    success: bool = Field(...)
    provider: str = Field(default="")
    error_message: str = Field(default="")
    available_models: list[str] = Field(default_factory=list)


class VerificationTest(BaseModel):
    """A dummy schema used purely to test if the AI can output correct JSON."""

    model_config = ConfigDict(frozen=True)
    success: bool = Field(...)


# Template Management


class TemplateQuestionConfig(BaseModel):
    """The setup for a single question inside a document template."""

    model_config = ConfigDict(frozen=True)
    question: str | None = None
    section: str | None = None
    default_answer: str | None = None
    context: str | None = None


class TemplateConfig(BaseModel):
    """The full setup for a document template, including all its questions."""

    model_config = ConfigDict(frozen=True)
    questions: list[TemplateQuestionConfig]
    description: str | None = None


class TemplateCreateQuestionData(BaseModel):
    """The data needed to create a single question when making a new template."""

    model_config = ConfigDict(frozen=True)
    text: str = Field(...)
    is_section: bool = Field(default=False)
    default_answer: str | None = Field(default=None)
    context: str | None = Field(default=None)


class TemplateCreateRequest(BaseModel):
    """The form data submitted to create an entirely new template."""

    model_config = ConfigDict(frozen=True)
    name: str = Field(...)
    description: str | None = Field(default=None)
    author: str | None = Field(default=None)
    questions: list[TemplateCreateQuestionData] = Field(...)


class TemplateRenameRequest(BaseModel):
    """The form data submitted to change a template's name."""

    model_config = ConfigDict(frozen=True)
    new_name: str = Field(...)


class TemplateSummaryResponse(BaseModel):
    """A quick overview of a template used for listing them in the UI."""

    model_config = ConfigDict(frozen=True)
    name: str
    description: str
    author: str
    is_custom: bool


class TemplateQuestionData(BaseModel):
    """Detailed information about a single question returned to the UI."""

    model_config = ConfigDict(frozen=True)
    text: str
    is_section: bool
    default_answer: str | None
    context: str | None
    sort_order: int


class TemplateDetailResponse(BaseModel):
    """The complete, detailed information for a specific template returned to the UI."""

    model_config = ConfigDict(frozen=True)
    name: str
    description: str | None
    author: str | None
    is_custom: bool
    questions: list[TemplateQuestionData]


# Task Management and Tracking


class TaskStatusResponse(BaseModel):
    """A quick status update on how a specific extraction job is progressing."""

    model_config = ConfigDict(frozen=True)
    task_id: TaskId
    status: str
    custom_name: str | None = None
    author: str | None = None
    target_document: str | None = None
    report: ExtractionReport | None = None
    source_context: str | None = None
    detail: str | None = None


class TaskProfile(BaseModel):
    """A detailed profile of a task, containing its history and full report."""

    model_config = ConfigDict(frozen=True)
    task_id: TaskId
    status: str
    custom_name: str | None = None
    target_document: str | None = None
    report: ExtractionReport | None = None
    source_context: str | None = None
    detail: str | None = None


class TaskRenameRequest(BaseModel):
    """The form data submitted to change the display name of a task."""

    model_config = ConfigDict(frozen=True)
    custom_name: str = Field(...)


class TaskReportUpdateRequest(BaseModel):
    """The data submitted when a user manually edits a task's extraction report."""

    model_config = ConfigDict(frozen=True)
    extracted_answers: dict[str, str] = Field(...)
    missing_information: list[str] = Field(...)


# Document Extraction and Reporting


class AnswerPair(BaseModel):
    """A single question and its extracted answer."""

    model_config = ConfigDict(frozen=True)
    question: str = Field(...)
    answer: str = Field(...)


class FormResponses(BaseModel):
    """The raw data extracted by the AI from a form or document."""

    model_config = ConfigDict(frozen=True)
    extracted_answers: list[AnswerPair] = Field(...)
    missing_information: list[str] = Field(...)


class TemplateQuestionsExtraction(BaseModel):
    """A list of questions extracted from a document that serves as a template."""

    model_config = ConfigDict(frozen=True)
    questions: list[str] = Field(...)


class ExtractionReport(BaseModel):
    """The final, polished report of all extracted data for a task."""

    model_config = ConfigDict(frozen=True)
    extracted_answers: dict[str, str] = Field(default_factory=dict)
    missing_information: list[str] = Field(default_factory=list)
    ordered_keys: list[str] = Field(default_factory=list)
    sections: list[str] = Field(default_factory=list)
    prefilled_keys: list[str] = Field(default_factory=list)

    @field_validator("ordered_keys", mode="before")
    @classmethod
    def deduplicate_keys(cls, value: list[str]) -> list[str]:
        """Ensures that no two questions in the report have the same exact
        identifier.
        """
        if not value:
            return value
        return list(dict.fromkeys(value))


class TokenUsageMetricsResponse(BaseModel):
    """The number of AI tokens consumed by a process."""

    model_config = ConfigDict(frozen=True)
    total_tokens_consumed: int = Field(0, ge=0)


# File and Project Metadata


class GlobalAttributesSchema(RootModel[dict[str, str | int | float | bool | None]]):
    """Generic custom attributes attached to a file or project."""

    pass


class FileMetadataSchema(BaseModel):
    """The physical details and status of an uploaded document."""

    model_config = ConfigDict(frozen=True)
    file_name: str
    file_size_bytes: int
    status: str
    variables: list[str]
    dimensions: dict[str, int]
    global_attributes: GlobalAttributesSchema


class ProjectSummaryPayloadSchema(BaseModel):
    """A high-level summary of an entire project and its dataset."""

    model_config = ConfigDict(frozen=True)
    project_unique_identifier: UUID = Field(...)
    experiment_name: str = Field(...)
    model_archetype: str = Field(...)
    datasets: list[FileMetadataSchema] = Field(...)


# Generic API Responses


class StatusMessageResponse(BaseModel):
    """A simple success or failure message returned to the UI."""

    model_config = ConfigDict(frozen=True)
    status: str
    message: str
