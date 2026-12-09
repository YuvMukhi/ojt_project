"""Local source content extractor -> ExtractedDocument (no Azure Document Intelligence needed)."""

from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document as DocxDocument
from pptx import Presentation

from deckgen.log import get_logger
from deckgen.schemas import ExtractedDocument, SourceSection

log = get_logger(__name__)

PLAIN_TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".csv", ".json"}
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_TABLE = re.compile(r"<table>.*?</table>", re.DOTALL)
_PAGE_MARKERS = re.compile(r"<!--\s*Page(Break|Header|Footer|Number)[^>]*-->\s*")


def split_sections(markdown: str) -> list[SourceSection]:
    sections: list[SourceSection] = []
    heading, level, lines = "Executive Overview", 1, []

    def flush() -> None:
        body = "\n".join(lines).strip()
        if body or heading != "Executive Overview":
            sections.append(
                SourceSection(
                    section_id=f"S{len(sections) + 1}",
                    heading=heading,
                    level=level,
                    markdown=body,
                )
            )

    for line in markdown.splitlines():
        match = _HEADING.match(line.strip())
        if match:
            flush()
            heading, level, lines = match.group(2).strip(), len(match.group(1)), []
        else:
            lines.append(line)
    flush()
    if not sections:
        sections.append(SourceSection(section_id="S1", heading="Overview", level=1, markdown=markdown.strip()))
    return sections


def extract_content(content_path: Path, work_dir: Path) -> ExtractedDocument:
    ext = content_path.suffix.lower()
    pages = 0

    if ext in PLAIN_TEXT_SUFFIXES:
        markdown = content_path.read_text(encoding="utf-8", errors="ignore")
    elif ext == ".docx":
        doc = DocxDocument(io.BytesIO(content_path.read_bytes()))
        lines: list[str] = []
        for p in doc.paragraphs:
            txt = p.text.strip()
            if not txt:
                continue
            style = (p.style.name or "").lower() if p.style else ""
            if "heading 1" in style or "title" in style:
                lines.append(f"# {txt}")
            elif "heading 2" in style:
                lines.append(f"## {txt}")
            else:
                lines.append(txt)
        markdown = "\n".join(lines)
    elif ext == ".pptx":
        prs = Presentation(io.BytesIO(content_path.read_bytes()))
        parts: list[str] = []
        for idx, slide in enumerate(prs.slides, start=1):
            texts = [sh.text.strip() for sh in slide.shapes if sh.has_text_frame and sh.text.strip()]
            if texts:
                parts.append(f"## Slide {idx}: {texts[0]}\n" + "\n".join(texts[1:]))
        markdown = "\n\n".join(parts)
        pages = len(prs.slides)
    else:
        markdown = content_path.read_text(encoding="utf-8", errors="ignore")

    markdown = _PAGE_MARKERS.sub("", markdown)
    (work_dir / "source.md").write_text(markdown, encoding="utf-8")
    sections = split_sections(markdown)
    document = ExtractedDocument(
        source_file=str(content_path),
        page_count=pages,
        sections=sections,
        tables_markdown=_TABLE.findall(markdown),
    )
    (work_dir / "extracted_content.json").write_text(document.model_dump_json(indent=2), encoding="utf-8")
    log.info("Extracted %d sections (%d chars)", len(sections), len(markdown))
    return document
