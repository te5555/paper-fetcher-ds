"""PDF text extraction using pymupdf."""

import logging
import re
from pathlib import Path

import pymupdf

logger = logging.getLogger(__name__)

# Patterns for figure captions
FIGURE_PATTERN = re.compile(
    r"^(?:Fig(?:ure|\.)\s*\d+[.:]\s*.+)$",
    re.MULTILINE | re.IGNORECASE,
)


def extract_text(pdf_path: str | Path) -> str:
    """Extract text content from a PDF file.

    Args:
        pdf_path: Path to the PDF file.

    Returns:
        Extracted text content.
    """
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        logger.error("PDF file not found: %s", pdf_path)
        return ""

    return _read_pdf(filename=str(pdf_path))


def extract_figures(pdf_path: str | Path) -> list[str]:
    """Extract figure captions from a PDF file.

    Args:
        pdf_path: Path to the PDF file.

    Returns:
        List of figure caption strings.
    """
    text = extract_text(pdf_path)
    if not text:
        return []

    captions = []
    for match in FIGURE_PATTERN.finditer(text):
        caption = match.group(0).strip()
        if len(caption) > 10:  # Filter out too-short matches
            captions.append(caption)

    return captions


def extract_figures_from_text(text: str) -> list[str]:
    """Extract figure captions from already-extracted text.

    Args:
        text: Extracted text content from a PDF.

    Returns:
        List of figure caption strings.
    """
    if not text:
        return []

    captions = []
    for match in FIGURE_PATTERN.finditer(text):
        caption = match.group(0).strip()
        if len(caption) > 10:
            captions.append(caption)

    return captions


def extract_from_bytes(pdf_bytes: bytes) -> str:
    """Extract text from PDF bytes (e.g., from a download).

    Args:
        pdf_bytes: Raw PDF content.

    Returns:
        Extracted text content.
    """
    return _read_pdf(stream=pdf_bytes)


def _read_pdf(*, filename: str | None = None, stream: bytes | None = None) -> str:
    """A failed page must not turn a partial download into apparent full text."""
    try:
        with pymupdf.open(filename=filename, stream=stream, filetype="pdf") as doc:
            if doc.needs_pass:
                logger.warning("PDF requires a password.")
                return ""
            text_parts = [text for page in doc if (text := page.get_text("text"))]
    except Exception as exc:
        logger.warning("Could not read PDF: %s", exc)
        return ""
    return _clean_text("\n\n".join(text_parts))


def _clean_text(text: str) -> str:
    """Clean up common PDF extraction artifacts."""
    # Remove excessive whitespace but preserve paragraph breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Remove hyphenation at line breaks
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    # Fix broken lines within paragraphs (single newline -> space)
    # But preserve double newlines (paragraph breaks)
    lines = text.split("\n")
    result = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            result.append("")
        elif (
            i + 1 < len(lines)
            and lines[i + 1].strip()
            and not stripped.endswith((".", ":", "?", "!"))
            and len(stripped) > 40
        ):
            result.append(stripped + " ")
        else:
            result.append(stripped + "\n")

    return "".join(result).strip()
