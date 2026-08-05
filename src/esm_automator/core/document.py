"""
Utilities for parsing and extracting text from documents.

Contains tools to parse text from PDFs, Word documents, and text files.
"""

from __future__ import annotations

import io
import json
import logging
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.shared import Pt, RGBColor

from src.esm_automator.core.models import (
    CorruptedDocumentError,
    DocumentExtractionError,
)

DEFAULT_DOCUMENT_TITLE: Final[str] = "Final Extracted Document"
DOCX_FONT_NAME: Final[str] = "Times New Roman"
DOCX_FONT_SIZE: Final[Pt] = Pt(12)
DOCX_TITLE_SIZE: Final[Pt] = Pt(24)
DOCX_FONT_COLOR: Final[RGBColor] = RGBColor(0, 0, 0)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from markitdown import MarkItDown

__all__: Final[list[str]] = [
    "build_docx",
    "build_json",
    "build_markdown",
    "extract_text",
    "get_supported_extensions",
]

logger: Final[logging.Logger] = logging.getLogger(__name__)


@cache
def _get_converter() -> MarkItDown:
    from markitdown import MarkItDown  # noqa: PLC0415

    return MarkItDown()


class DocumentExtractor(Protocol):
    def extract(self, path: Path) -> str: ...


class PlainTextExtractor:
    def extract(self, path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8").strip()
        except UnicodeDecodeError as decode_error:
            logger.error(
                f"Encoding mismatch on text parsing for: {path.name}", exc_info=True
            )
            raise CorruptedDocumentError(
                f"File '{path.name}' contains invalid non UTF-8 characters"
            ) from decode_error
        except OSError as os_error:
            raise DocumentExtractionError(
                f"System unable to process file read at '{path.name}'"
            ) from os_error


class ComplexDocumentExtractor:
    def extract(self, path: Path) -> str:
        try:
            converter = _get_converter()
            result = converter.convert(str(path.absolute()))
            return result.text_content.strip()
        except ValueError as value_error:
            logger.error(f"MarkItDown unable to parse {path.name}", exc_info=True)
            raise CorruptedDocumentError(
                f"Invalid structure mapping in: '{path.name}'"
            ) from value_error


class ExtractorRegistry:
    def __init__(self) -> None:
        self._registry: dict[str, DocumentExtractor] = {}

        plain_text_extractor = PlainTextExtractor()
        complex_extractor = ComplexDocumentExtractor()

        for ext in [".txt", ".md", ".csv", ".yaml", ".yml"]:
            self._registry[ext] = plain_text_extractor

        for ext in [".pdf", ".docx", ".xlsx", ".pptx"]:
            self._registry[ext] = complex_extractor

    def get_extractor(self, extension: str) -> DocumentExtractor | None:
        return self._registry.get(extension.lower())

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return tuple(self._registry.keys())


_registry = ExtractorRegistry()


def get_supported_extensions() -> tuple[str, ...]:
    return _registry.supported_extensions


def build_json(extracted: Mapping[str, str], missing: Sequence[str], title: str) -> str:
    return json.dumps(
        {"title": title, "extracted": extracted, "missing": missing}, indent=2
    )


def extract_text(file_path: Path) -> str:
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found {path.absolute()}")

    extractor = _registry.get_extractor(path.suffix)
    if not extractor:
        raise ValueError(
            f"Unsupported file format mapping request: '{path.suffix.lower()}'"
        )

    logger.debug(f"Extracting text from {path.name} using mapped extractor.")
    return extractor.extract(path).strip()


def build_markdown(
    extracted: Mapping[str, str],
    missing: Sequence[str],
    title: str = DEFAULT_DOCUMENT_TITLE,
) -> str:
    document_blocks = [f"# {title}\n\n"]
    for question_text, answer_text in extracted.items():
        document_blocks.append(f"### {question_text}\n{answer_text}\n\n")

    for missing_question in (
        question for question in missing if question not in extracted
    ):
        document_blocks.append(f"### {missing_question}\n*No answer provided*\n\n")

    return "".join(document_blocks)


def build_docx(
    extracted: Mapping[str, str],
    missing: Sequence[str],
    title: str = DEFAULT_DOCUMENT_TITLE,
) -> bytes:
    word_document = Document()

    styles_to_update = ["Normal", "Heading 1", "Heading 2", "Heading 3"]
    for style_name in styles_to_update:
        if style_name in word_document.styles:
            style = word_document.styles[style_name]
            style.font.color.rgb = DOCX_FONT_COLOR
            style.font.name = DOCX_FONT_NAME
            style.font.size = DOCX_FONT_SIZE

            if hasattr(style, "paragraph_format"):
                style.paragraph_format.line_spacing_rule = WD_LINE_SPACING.DOUBLE

    title_paragraph = word_document.add_paragraph()
    title_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_paragraph.add_run(title)
    title_run.bold = True
    title_run.font.size = DOCX_TITLE_SIZE

    all_questions = list(extracted.keys())
    for missing_question in missing:
        if missing_question not in all_questions:
            all_questions.append(missing_question)

    for question_text in all_questions:
        answer_text = extracted.get(question_text, "").strip()

        word_document.add_heading(question_text, level=2)
        if answer_text:
            word_document.add_paragraph(answer_text)
        else:
            missing_paragraph = word_document.add_paragraph()
            missing_paragraph.add_run("No answer provided").italic = True

    file_buffer = io.BytesIO()
    word_document.save(file_buffer)
    return file_buffer.getvalue()
