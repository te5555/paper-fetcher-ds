"""Data models for paper-fetcher."""

import json
import re
from dataclasses import asdict, dataclass, field

DOI_PATTERN = re.compile(r"^10\.\d{4,9}/[^\s]+$")
MIN_FULLTEXT_LEN = 1000


@dataclass
class Paper:
    """Represents a fetched academic paper."""

    doi: str = ""
    title: str = ""
    authors: list[str] = field(default_factory=list)
    journal: str = ""
    year: int | None = None
    abstract: str = ""
    full_text: str = ""
    figures: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    source: str = ""  # "ezproxy" | "open_access" | "arxiv" | "local_pdf"
    pdf_path: str = ""
    url: str = ""
    preview: str = ""
    access_issue: str = ""
    oa_evidence: str = ""

    def to_json(self, indent: int = 2) -> str:
        """Serialize to JSON string."""
        return json.dumps(asdict(self), indent=indent, ensure_ascii=False)

    def to_markdown(self, include_pdf_path: bool = False) -> str:
        """Render as Markdown for Claude consumption."""
        lines = []
        lines.append(f"# {self.title or 'Untitled'}")
        lines.append("")
        if self.authors:
            lines.append(f"**Authors:** {', '.join(self.authors)}")
        if self.journal:
            lines.append(f"**Journal:** {self.journal}")
        if self.year:
            lines.append(f"**Year:** {self.year}")
        if self.doi:
            lines.append(f"**DOI:** {self.doi}")
        if self.source:
            lines.append(f"**Source:** {self.source}")
        if include_pdf_path and self.pdf_path:
            lines.append(f"**PDF saved to:** {self.pdf_path}")
        lines.append("")

        if self.abstract:
            lines.append("## Abstract")
            lines.append("")
            lines.append(self.abstract)
            lines.append("")

        if self.full_text:
            lines.append("## Full Text")
            lines.append("")
            lines.append(self.full_text)
            lines.append("")
        elif self.preview:
            lines.extend(["## Preview", "", self.preview, ""])

        if self.figures:
            lines.append("## Figures")
            lines.append("")
            for i, fig in enumerate(self.figures, 1):
                lines.append(f"**Figure {i}:** {fig}")
            lines.append("")

        if self.references:
            lines.append("## References")
            lines.append("")
            for ref in self.references:
                lines.append(f"- {ref}")
            lines.append("")

        return "\n".join(lines)

    def to_text(self) -> str:
        """Plain text output (minimal tokens for Claude)."""
        parts = []
        if self.title:
            parts.append(self.title)
            parts.append("")
        if self.abstract:
            parts.append(self.abstract)
            parts.append("")
        if self.full_text:
            parts.append(self.full_text)
        elif self.preview:
            parts.extend(["Preview:", self.preview])
        return "\n".join(parts)

    @classmethod
    def from_json(cls, data: str | dict) -> "Paper":
        """Deserialize from JSON string or dict."""
        if isinstance(data, str):
            data = json.loads(data)
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
