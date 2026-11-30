"""
Document generation and LLM orchestration.

Formats extracted text into a prompt, sends it to the configured LLM provider,
and parses the structured response into an ExtractionReport.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from src.esm_automator.core.config import (
    PipelineSettings,
    read_prompts_yaml,
    read_templates_yaml,
)
from src.esm_automator.core.models import (
    AgentConfigurationError,
    AgentExecutionError,
    ExtractionReport,
    FormResponses,
    TemplateConfig,
    TemplateQuestionConfig,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from src.esm_automator.core.providers import LLMProvider

__all__ = ["DocumentGenerator"]

logger: logging.Logger = logging.getLogger(__name__)


def _read_custom_instructions(custom_prompt_file: Path) -> str | None:
    try:
        return custom_prompt_file.read_text(encoding="utf-8").strip()
    except OSError as read_error:
        logger.warning(f"Could not read custom_instructions.txt: {read_error}")
        return None


def _check_yaml_exists(uploads_path: Path) -> bool:
    if not uploads_path.exists():
        return False
    return any(
        staged_file.suffix.lower() in {".yaml", ".yml"}
        for staged_file in uploads_path.iterdir()
        if staged_file.is_file()
    )


class DocumentGenerator:
    __slots__ = ("instructions", "provider", "templates")

    instructions: str
    templates: dict[str, TemplateConfig]

    def __init__(self, provider: LLMProvider, instructions: str | None = None) -> None:
        if not provider:
            raise ValueError("An active LLM provider must be present!")
        self.provider = provider

        data = read_templates_yaml()
        if not data.DOCUMENT_TEMPLATES:
            raise AgentConfigurationError("templates.yaml file is missing/empty.")

        prompt_data = read_prompts_yaml()
        default_instructions = prompt_data.DEFAULT_LLM_INSTRUCTIONS
        self.templates = data.DOCUMENT_TEMPLATES
        self.instructions = (
            instructions if instructions is not None else default_instructions
        )

    def __repr__(self) -> str:
        return f"DocumentGenerator(provider={self.provider})"

    def __str__(self) -> str:
        return (
            f"Document Generator Module "
            f"[Bound to Engine: {self.provider.__class__.__name__}]"
        )

    @staticmethod
    async def build_final_instructions_async(
        active_config: PipelineSettings,
        staging_path: Path,
        existing_answers: str | None = None,
    ) -> str | None:
        blocks = [getattr(active_config, "generator_system_prompt", "")]
        uploads_path = staging_path / "uploads"

        has_yaml = await asyncio.to_thread(_check_yaml_exists, uploads_path)
        yaml_prompt = getattr(active_config, "yaml_system_prompt", "")

        if yaml_prompt and has_yaml:
            blocks.append(f"\n\n{yaml_prompt}")

        yaml_config = read_prompts_yaml()

        if existing_answers:
            blocks.append(
                "\n\n"
                + yaml_config.PROMPT_UPDATE_CONTEXT.format(
                    existing_answers=existing_answers
                )
            )

        custom_file = uploads_path / "custom_instructions.txt"
        if custom_file.exists():
            custom_text = await asyncio.to_thread(
                _read_custom_instructions, custom_file
            )
            if custom_text:
                blocks.append(
                    "\n\n"
                    + yaml_config.PROMPT_USER_OVERRIDES.format(custom_text=custom_text)
                )

        final_instructions = "".join(blocks).strip()
        return final_instructions if final_instructions else None

    def execute_extraction(
        self, target_questions: Sequence[TemplateQuestionConfig], content_payload: str
    ) -> ExtractionReport:
        if not target_questions:
            return ExtractionReport()

        user_prompt, ordered_keys, sections, prefilled_answers = (
            PromptAssembler.build_extraction_prompt(target_questions, content_payload)
        )

        if not ordered_keys:
            return ExtractionReport()

        try:
            validated_data: FormResponses = self.provider.generate_structured(
                prompt=user_prompt,
                system_instruction=self.instructions,
                response_schema=FormResponses,
            )
        except (ValueError, TypeError, RuntimeError) as error:
            logger.error(
                "Failed to communicate with AI API backend model engines!",
                exc_info=True,
            )
            error_str = str(error)
            if "EOF while parsing" in error_str or "EOF" in error_str:
                raise AgentExecutionError(
                    "The AI model ran out of output tokens before it "
                    "could finish extracting the data. The document "
                    "may be too large or the required JSON response "
                    "is too long."
                ) from error

            raise AgentExecutionError(
                "Could not get a response from the AI model API"
            ) from error

        return PromptAssembler.process_responses(
            validated_data, ordered_keys, sections, prefilled_answers
        )


class PromptAssembler:
    @staticmethod
    def build_extraction_prompt(
        target_questions: Sequence[TemplateQuestionConfig], content_payload: str
    ) -> tuple[str, list[str], list[str], dict[str, str]]:
        questions_df = pd.DataFrame([q.model_dump() for q in target_questions])
        questions_df["is_section"] = questions_df["section"].fillna("").ne("")
        has_question = questions_df["question"].fillna("").ne("")
        valid_mask = has_question | questions_df["is_section"]
        questions_df = questions_df[valid_mask].copy()

        if questions_df.empty:
            return "", [], [], {}

        questions_df["text"] = np.where(
            questions_df["is_section"],
            questions_df["section"].astype(str),
            questions_df["question"].astype(str),
        )

        ordered_keys = questions_df["text"].tolist()
        sections = questions_df.loc[questions_df["is_section"], "text"].tolist()

        prefilled_sections = pd.Series(
            "", index=questions_df[questions_df["is_section"]]["text"]
        )
        default_answer_mask = (~questions_df["is_section"]) & questions_df[
            "default_answer"
        ].notna()
        prefilled_defaults = pd.Series(
            questions_df.loc[default_answer_mask, "default_answer"].astype(str).values,
            index=questions_df.loc[default_answer_mask, "text"],
        )
        prefilled_answers = pd.concat(
            [prefilled_sections, prefilled_defaults]
        ).to_dict()

        questions_df["has_context"] = questions_df["context"].notna() & questions_df[
            "context"
        ].astype(bool)

        section_questions = np.where(
            questions_df["has_context"],
            "\n[SECTION]: "
            + questions_df["text"]
            + "\n[INSTRUCTIONS]: "
            + questions_df["context"].astype(str),
            "\n[SECTION]: " + questions_df["text"],
        )

        standard_questions = np.where(
            questions_df["has_context"],
            "- "
            + questions_df["text"]
            + " (Note: "
            + questions_df["context"].astype(str)
            + ")",
            "- " + questions_df["text"],
        )

        questions_df["formatted"] = np.where(
            questions_df["is_section"], section_questions, standard_questions
        )
        questions_df.loc[
            (~questions_df["is_section"]) & questions_df["default_answer"].notna(),
            "formatted",
        ] = ""

        questions_to_ask = questions_df.loc[
            questions_df["formatted"] != "", "formatted"
        ].tolist()
        formatted_questions = "\n".join(questions_to_ask)

        yaml_config = read_prompts_yaml()
        user_prompt = yaml_config.PROMPT_FINAL_ASSEMBLY.format(
            formatted_questions=formatted_questions, content_payload=content_payload
        )
        return user_prompt, ordered_keys, sections, prefilled_answers

    @staticmethod
    def process_responses(
        validated_data: FormResponses,
        ordered_keys: list[str],
        sections: list[str],
        prefilled_answers: dict[str, str],
    ) -> ExtractionReport:
        extracted_df = pd.DataFrame(
            [item.model_dump() for item in validated_data.extracted_answers]
        )
        extracted_df = extracted_df.drop_duplicates(subset=["question"], keep="last")
        raw_answers = pd.Series(dtype=str)

        if not extracted_df.empty:
            raw_answers = pd.Series(
                extracted_df["answer"].values, index=extracted_df["question"]
            ).str.strip()

        final_series = pd.Series(index=ordered_keys, dtype=str)
        final_series.loc[sections] = ""

        if prefilled_answers:
            final_series.update(pd.Series(prefilled_answers))

        remaining_mask = final_series.isna()
        available_raw = raw_answers[
            raw_answers.index.intersection(final_series[remaining_mask].index)
        ]

        is_empty = (
            available_raw.str.lower().isin(["n/a", "na", "none", ""])
            | available_raw.isna()
        )
        valid_raw = available_raw[~is_empty]

        final_series.update(valid_raw)

        missing_mask = final_series.isna()
        final_series = final_series.fillna("")

        missing_info_set = set(validated_data.missing_information)
        missing_info_set.update(final_series[missing_mask].index.tolist())

        return ExtractionReport(
            extracted_answers=final_series.to_dict(),
            missing_information=list(missing_info_set),
            ordered_keys=ordered_keys,
            sections=sections,
            prefilled_keys=list(prefilled_answers.keys()),
        )
