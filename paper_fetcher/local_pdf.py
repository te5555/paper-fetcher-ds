"""Offline PDF checks and a separate store of individual, user-approved texts."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import unquote

import pymupdf

from .models import DOI_PATTERN, MIN_FULLTEXT_LEN, Paper


_MAX_BYTES = 64 * 1024 * 1024
_PAGE = re.compile(r"(?m)^\[PDF page ([0-9]+)\]$")
_LABEL = r"(?:\bdoi(?:[ \t]*[:：]\s*|[ \t]+)|https?://(?:dx\.)?doi\.org/)"
_ARTICLE_DOI = re.compile(_LABEL + r"(10\.\d{4,9}/\S+)", re.I)
_END_DOI = re.compile(r"doi[ \t]*[:：][ \t]*(10\.\d{4,9}/\S+)", re.I)
_ABSTRACT = r"(?im)^\s*(?:abstract\b|摘要)"
_REFERENCES = r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography|参考文献)\s*[:：]?\s*$"
_SECTION = (
    r"(?im)^\s*(?:\d+\.?\s+)?(?:introduction|background|methods|methodology|"
    r"materials and methods|experimental|results(?: and discussion)?|discussion|"
    r"引言|绪论|实验|结果)[ \t]*[:：]?[ \t]*$"
)


def _doi(value: str) -> str:
    value = re.sub("^" + _LABEL, "", value.strip(), flags=re.I)
    if not DOI_PATTERN.fullmatch(value):
        raise ValueError("Invalid DOI.")
    return value.casefold()


def _read_pages(path: Path) -> list[str]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Select a regular PDF file.")
    if path.stat().st_size > _MAX_BYTES:
        raise ValueError("PDF exceeds 64 MiB.")
    try:
        with pymupdf.open(filename=str(path), filetype="pdf") as doc:
            if not doc.is_pdf or doc.needs_pass:
                raise ValueError
            return [page.get_text("text").strip() for page in doc]
    except Exception as exc:
        raise ValueError("The PDF is unreadable or password-protected.") from exc


def _verify(pages: list[str], doi: str, confirm_doi: bool):
    # Exclude page markers, long abstracts and references from the body threshold.
    body_pages = []
    values = []
    for page in pages:
        before, *references = re.split(_REFERENCES, page, maxsplit=1)
        body_pages.append(before)
        if references:
            # Some journals print the article DOI just above References.
            # Require a standalone label on that page, never a cited URL.
            line = before.rstrip().rpartition("\n")[2].strip()
            if match := _END_DOI.fullmatch(line):
                values.append(match.group(1))
            break
    text = "\n".join(body_pages)
    if re.search(r"(?im)^\s*(?:article preview|preview only|this is a preview of subscription content)\b", text):
        raise ValueError("Only a preview is available in the PDF.")
    abstract = re.search(_ABSTRACT, text)
    if abstract:
        section = re.search(_SECTION, text[abstract.end():])
        text = text[abstract.end() + section.start():] if section else ""
    if len(" ".join(text.split())) < MIN_FULLTEXT_LEN:
        raise ValueError("Insufficient article text in the PDF.")

    # A DOI in a bibliography or an in-text citation is not an article identifier.
    first = body_pages[0]
    header = re.split(_ABSTRACT, re.split(_SECTION, first, maxsplit=1)[0], maxsplit=1)[0]
    values.extend(_ARTICLE_DOI.findall(header))
    # A journal issue or volume can precede the DOI in the first-page footer.
    for line in first.strip().splitlines()[-2:]:
        footer = re.sub(r"^.+\b(?:19|20)\d{2}\b[^;]*;\s*", "", line.strip())
        if match := _ARTICLE_DOI.fullmatch(footer):
            values.append(match.group(1))
    found = {unquote(value).rstrip(".,;").casefold() for value in values}
    if found and found != {doi}:
        raise ValueError("The article DOI in the PDF conflicts with the supplied DOI.")
    if not found and not confirm_doi:
        raise ValueError("No article DOI detected. Verify the PDF manually before using --confirm-doi.")


def _record(doi: str, directory: Path) -> Path:
    if directory.is_symlink():
        raise ValueError("Linked import directories are not supported.")
    key = hashlib.sha256(doi.encode("utf-8")).hexdigest()
    return directory / f"{key}.json"


def _approved_record(paper: Paper) -> dict:
    return {"allow_mcp": True, "source": "local_pdf", "doi": paper.doi, "full_text": paper.full_text}


def _page_offsets(text: str) -> list[int]:
    starts = []
    for number, label in enumerate(_PAGE.finditer(text), 1):
        if label.group(1) != str(number):
            raise ValueError("Inconsistent PDF page numbers.")
        starts.append(label.start())
    if not starts or starts[0] != 0:
        raise ValueError("Missing PDF page numbers.")
    return [*starts, len(text)]


def import_pdf(
    path: Path, doi: str, directory: Path, *, allow_mcp: bool = False, confirm_doi: bool = False,
) -> Paper:
    """Read a CLI-selected file locally. Persist no text unless explicitly allowed."""
    doi = _doi(doi)
    pages = _read_pages(path)
    _verify(pages, doi, confirm_doi)
    # Markers printed inside a paper cannot introduce artificial page breaks.
    escaped = (_PAGE.sub(r"> \g<0>", page) for page in pages)
    text = "\n\n".join(f"[PDF page {n}]\n{page}" for n, page in enumerate(escaped, 1))
    paper = Paper(doi=doi, source="local_pdf", full_text=text)
    if allow_mcp:
        record = _record(doi, directory)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = tempfile.NamedTemporaryFile(dir=directory, delete=False, mode="w", encoding="utf-8")
        try:
            with tmp:
                json.dump(_approved_record(paper), tmp, ensure_ascii=False)
            os.replace(tmp.name, record)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return paper


def load_import(doi: str, directory: Path) -> Paper | None:
    """MCP may look up an approved text by DOI, never by a supplied file path."""
    try:
        doi = _doi(doi)
        record = _record(doi, directory)
        if record.is_symlink() or not record.is_file():
            return None
        data = json.loads(record.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        text = data.get("full_text")
        if not isinstance(text, str) or len(text.strip()) < MIN_FULLTEXT_LEN:
            return None
        _page_offsets(text)
        paper = Paper(doi=doi, source="local_pdf", full_text=text)
        return paper if data == _approved_record(paper) else None
    except (OSError, ValueError):
        return None


def read_page(paper: Paper, page: int) -> str:
    """Return exactly one physical PDF page, with the DOI and 1-based index."""
    offsets = _page_offsets(paper.full_text)
    if paper.source != "local_pdf" or not 1 <= page < len(offsets):
        raise ValueError("PDF page out of range.")
    text = paper.full_text[offsets[page - 1]:offsets[page]]
    return f"{paper.doi}\n{text.rstrip()}"


def page_count(paper: Paper) -> int:
    """Count physical page labels only in a validated local import."""
    return len(_page_offsets(paper.full_text)) - 1


def forget_import(doi: str, directory: Path) -> bool:
    """Remove only the approved text, leaving the user's PDF in place."""
    if load_import(doi, directory) is None:
        return False
    _record(_doi(doi), directory).unlink()
    return True
