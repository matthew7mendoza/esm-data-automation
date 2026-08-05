"""
Application configuration and settings management.

Handles loading settings from files and managing the overall state of the application.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Final, TypedDict, cast

import yaml
from dotenv import dotenv_values, load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.esm_automator.core.models import (
    FormTemplatesConfig,
    PromptConfig,
    UiContentConfig,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "AppSettings",
    "ConfigError",
    "PipelineSettings",
    "get_system_templates",
    "read_app_settings",
    "read_prompts_yaml",
    "read_templates_yaml",
    "settings_engine",
]

logger: Final[logging.Logger] = logging.getLogger(__name__)

STORAGE_DIR: Final[Path] = Path(os.getenv("ESM_DATA_DIR", "data")).resolve()
RUNTIME_SETTINGS_FILE: Final[Path] = STORAGE_DIR / "runtime_settings.json"
CONFIG_DIR: Final[Path] = Path(os.getenv("ESM_CONFIG_DIR", "config"))

load_dotenv(dotenv_path=CONFIG_DIR / ".env", override=True)


class ConfigError(Exception):
    pass


class ValidationSettings(TypedDict, total=False):
    invalid_model_keywords: list[str]
    success_check_prompt: str


class AppSettings(TypedDict, total=False):
    validation: ValidationSettings


def read_prompts_yaml() -> PromptConfig:
    yaml_path: Final[Path] = CONFIG_DIR / "prompts.yaml"
    if not yaml_path.exists():
        return PromptConfig()
    try:
        raw_text = yaml_path.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw_text) or {}
        return PromptConfig(**parsed)
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"Failed to read or parse prompts.yaml: {error}") from error


def read_templates_yaml() -> FormTemplatesConfig:
    yaml_path: Final[Path] = CONFIG_DIR / "templates.yaml"
    if not yaml_path.exists():
        return FormTemplatesConfig()
    try:
        raw_text = yaml_path.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw_text) or {}
        return FormTemplatesConfig(**parsed)
    except (OSError, yaml.YAMLError) as error:
        raise ConfigError(f"Failed to read or parse templates.yaml: {error}") from error


def get_system_templates() -> frozenset[str]:
    config = read_templates_yaml()
    return frozenset(config.DOCUMENT_TEMPLATES.keys())


def read_app_settings() -> AppSettings:
    app_settings_path: Final[Path] = CONFIG_DIR / "app_settings.yaml"
    if not app_settings_path.exists():
        return {}
    try:
        raw_text = app_settings_path.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw_text) or {}
        return cast("AppSettings", parsed)
    except (OSError, yaml.YAMLError) as error:
        logger.warning(f"Failed to read app_settings.yaml: {error}")
        return {}


def read_ui_content_yaml() -> UiContentConfig:
    content_path: Final[Path] = CONFIG_DIR / "content.yaml"
    if not content_path.exists():
        return UiContentConfig()
    try:
        raw_text = content_path.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw_text) or {}
        return UiContentConfig(**parsed)
    except (OSError, yaml.YAMLError) as error:
        logger.warning(f"Failed to read content.yaml: {error}")
        return UiContentConfig()


class PipelineSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(CONFIG_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        validate_assignment=True,
        populate_by_name=True,
    )
    llm_temperature: float = Field(0.0, ge=0.0, le=1.0)
    api_key_input: str = Field(
        default="unconfigured_custom_key_fallback", alias="CUSTOM_PROVIDER_API_KEY"
    )
    generator_system_prompt: str = Field(default="")
    yaml_system_prompt: str = Field(default="")
    database_endpoint: str = Field(
        default=f"sqlite+aiosqlite:///{STORAGE_DIR / 'esm_form_automation.db'}",
        alias="DATABASE_URL",
    )
    global_chosen_engine: str = Field(default="gemini")
    custom_key_name: str = Field(default="")
    recognized_provider: str = Field(default="")
    custom_api_keys: dict[str, str] = Field(default_factory=dict)
    masked_custom_api_keys: dict[str, str] = Field(default_factory=dict)
    custom_key_providers: dict[str, str] = Field(default_factory=dict)
    custom_key_models: dict[str, str] = Field(default_factory=dict)
    custom_key_base_urls: dict[str, str] = Field(default_factory=dict)
    main_provider: str = Field(default="gemini", alias="MAIN_PROVIDER")
    max_background_workers: int = Field(default=2)
    extraction_timeout_seconds: float = Field(default=60.0)
    api_request_timeout_seconds: float = Field(default=10.0)
    api_generation_timeout_seconds: float = Field(default=180.0)
    polling_max_attempts: int = Field(default=450)
    polling_delay_seconds: int = Field(default=2)

    def get_current(self) -> PipelineSettings:
        return self

    @property
    def env_secrets(self) -> dict[str, str]:
        """Provides a safe, parsed dictionary of .env secrets
        without directly exposing os.environ.
        """

        env_path = CONFIG_DIR / ".env"
        if not env_path.exists():
            return {}
        return {
            env_key: str(env_value)
            for env_key, env_value in dotenv_values(env_path).items()
            if env_key and env_value
        }

    def _save_runtime_settings(self) -> None:
        try:
            STORAGE_DIR.mkdir(parents=True, exist_ok=True)
            payload = self.model_dump(
                exclude={
                    "api_key_input",
                    "main_provider",
                    "database_endpoint",
                    "global_chosen_engine",
                    "max_background_workers",
                    "extraction_timeout_seconds",
                    "api_request_timeout_seconds",
                    "api_generation_timeout_seconds",
                }
            )
            raw_text = json.dumps(payload, indent=2)
            RUNTIME_SETTINGS_FILE.write_text(raw_text, encoding="utf-8")
        except OSError as error:
            raise ConfigError(f"Failed to update tracking cache: {error}") from error

    def update_runtime(
        self, updates: Mapping[str, str | float | Mapping[str, str]]
    ) -> None:
        for key, value in updates.items():
            if not hasattr(self, key):
                continue
            setattr(self, key, value)

        if (
            self.custom_key_name
            and self.api_key_input
            and self.api_key_input != "unconfigured_custom_key_fallback"
        ):
            self.custom_api_keys[self.custom_key_name] = self.api_key_input
            mask_length = len(self.api_key_input)
            masked_key = (
                f"{self.api_key_input[:5]}...{self.api_key_input[-4:]}"
                if mask_length > 10
                else "***"
            )
            self.masked_custom_api_keys[self.custom_key_name] = masked_key

        self._save_runtime_settings()

    def remove_custom_engine(self, engine_name: str) -> None:
        self.custom_key_providers.pop(engine_name, None)
        self.custom_key_models.pop(engine_name, None)
        self.custom_key_base_urls.pop(engine_name, None)
        self.custom_api_keys.pop(engine_name, None)
        self.masked_custom_api_keys.pop(engine_name, None)

        if self.global_chosen_engine == engine_name:
            self.global_chosen_engine = self.main_provider.lower()

        self._save_runtime_settings()

    def reset_to_factory_defaults(self) -> None:
        raw_yaml = read_prompts_yaml()
        self.llm_temperature = 0.0
        self.generator_system_prompt = str(raw_yaml.DEFAULT_LLM_INSTRUCTIONS).strip()
        self.yaml_system_prompt = str(raw_yaml.YAML_CONTEXT_INSTRUCTIONS).strip()
        self.global_chosen_engine = self.main_provider.lower()
        self.custom_key_name = ""
        self.recognized_provider = ""
        if RUNTIME_SETTINGS_FILE.exists():
            try:
                RUNTIME_SETTINGS_FILE.unlink()
            except OSError as error:
                raise ConfigError(
                    f"Failed to clear local cached rules: {error}"
                ) from error


def _load_initial_settings() -> PipelineSettings:
    raw_yaml = read_prompts_yaml()
    settings = PipelineSettings(
        generator_system_prompt=str(raw_yaml.DEFAULT_LLM_INSTRUCTIONS).strip(),
        yaml_system_prompt=str(raw_yaml.YAML_CONTEXT_INSTRUCTIONS).strip(),
    )

    if not RUNTIME_SETTINGS_FILE.exists():
        settings.global_chosen_engine = settings.main_provider.lower()
        return settings

    try:
        raw_text = RUNTIME_SETTINGS_FILE.read_text(encoding="utf-8")
        file_data = json.loads(raw_text)
        for key, value in file_data.items():
            if key in {
                "main_provider",
                "database_endpoint",
                "global_chosen_engine",
                "max_background_workers",
                "extraction_timeout_seconds",
                "api_request_timeout_seconds",
                "api_generation_timeout_seconds",
            }:
                continue
            if not hasattr(settings, key):
                continue
            setattr(settings, key, value)
    except (OSError, json.JSONDecodeError) as error:
        logger.warning(f"Failed to read runtime settings: {error}")

    settings.global_chosen_engine = settings.main_provider.lower()
    return settings


settings_engine: Final[PipelineSettings] = _load_initial_settings()
