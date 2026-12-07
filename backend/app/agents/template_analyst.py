"""Deterministic PPTX/DOCX Template Analyst.

Inspects a .pptx or .docx file and extracts slides/sections, {{placeholders}},
estimated text capacity, and image/table slots into a structured JSON spec.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from docx import Document
from pptx import Presentation

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def _slot_kind(name: str) -> str:
    lower = name.lower()
    if "chart" in lower or "image" in lower or "plot" in lower or "visual" in lower:
        if "title" in lower or "takeaway" in lower or "caption" in lower:
            return "text"
        return "chart"
    if "table" in lower:
        return "table"
    return "text"


def _estimate_pptx_capacity(width_emu: int, height_emu: int, slot_name: str) -> int:
    if "title" in slot_name.lower():
        return 70
    if "subtitle" in slot_name.lower():
        return 120
    # Approximate character capacity from box area (1 inch = 914400 EMU)
    w_in = max(1.0, width_emu / 914400.0)
    h_in = max(0.5, height_emu / 914400.0)
    return int(min(900, max(80, w_in * h_in * 38)))


def analyze_pptx(path: Path) -> dict[str, Any]:
    prs = Presentation(str(path))
    slides_info: list[dict[str, Any]] = []
    all_placeholders: list[dict[str, Any]] = []

    for idx, slide in enumerate(prs.slides, start=1):
        slide_placeholders: list[dict[str, Any]] = []
        shapes_meta: list[dict[str, Any]] = []
        for s_idx, shape in enumerate(slide.shapes):
            text = shape.text if shape.has_text_frame else ""
            found = PLACEHOLDER_RE.findall(text)
            shapes_meta.append(
                {
                    "shape_index": s_idx,
                    "name": shape.name,
                    "left": int(shape.left),
                    "top": int(shape.top),
                    "width": int(shape.width),
                    "height": int(shape.height),
                }
            )
            for ph in found:
                kind = _slot_kind(ph)
                entry = {
                    "name": ph,
                    "kind": kind,
                    "slide": idx,
                    "max_chars": _estimate_pptx_capacity(int(shape.width), int(shape.height), ph) if kind == "text" else 0,
                }
                slide_placeholders.append(entry)
                all_placeholders.append(entry)

        slides_info.append(
            {
                "slide_number": idx,
                "layout": slide.slide_layout.name,
                "placeholders": slide_placeholders,
                "shape_count": len(shapes_meta),
            }
        )

    return {
        "file_type": "pptx",
        "slide_count": len(slides_info),
        "slides": slides_info,
        "placeholders": all_placeholders,
    }


def analyze_docx(path: Path) -> dict[str, Any]:
    doc = Document(str(path))
    sections: list[dict[str, Any]] = []
    all_placeholders: list[dict[str, Any]] = []

    current_heading = "Document"
    for idx, para in enumerate(doc.paragraphs):
        style_name = (para.style.name or "").lower() if para.style else ""
        if "heading" in style_name or "title" in style_name:
            current_heading = para.text.strip() or current_heading
            sections.append({"paragraph_index": idx, "heading": current_heading, "style": style_name})
        found = PLACEHOLDER_RE.findall(para.text)
        for ph in found:
            kind = _slot_kind(ph)
            max_chars = 90 if "title" in ph.lower() else (160 if "subtitle" in ph.lower() else 1200)
            all_placeholders.append(
                {
                    "name": ph,
                    "kind": kind,
                    "section": current_heading,
                    "max_chars": max_chars if kind == "text" else 0,
                }
            )

    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                for ph in PLACEHOLDER_RE.findall(cell.text):
                    all_placeholders.append(
                        {
                            "name": ph,
                            "kind": _slot_kind(ph),
                            "section": "Table",
                            "max_chars": 200,
                        }
                    )

    return {
        "file_type": "docx",
        "section_count": len(sections),
        "sections": sections,
        "placeholders": all_placeholders,
    }


def analyze_template(path: Path, file_type: str) -> dict[str, Any]:
    ft = file_type.lower().lstrip(".")
    if ft == "pptx":
        return analyze_pptx(path)
    if ft == "docx":
        return analyze_docx(path)
    raise ValueError(f"Unsupported template type: {file_type}")
