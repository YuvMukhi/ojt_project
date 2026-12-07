"""Deterministic Report QA Agent.

Checks generated PPTX/DOCX reports for:
  1. Unreplaced / empty {{placeholders}}
  2. Text overflow (auto-fixes by shrinking font size in PPTX)
  3. Overlapping shapes/images in PPTX
  4. Numeric lineage verification: ensures numbers in the output exist in the lineage record
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from docx import Document
from pptx import Presentation
from pptx.util import Pt

PLACEHOLDER_RE = re.compile(r"\{\{\s*[a-zA-Z0-9_]+\s*\}\}")
NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:,\d{3})*(?:\.\d+)?)")


@dataclass
class QAResult:
    passed: bool
    auto_fixes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _normalize_num(token: str) -> str:
    cleaned = token.replace(",", "")
    try:
        f = float(cleaned)
        if f.is_integer():
            return str(int(f))
        return f"{f:.2f}".rstrip("0").rstrip(".")
    except ValueError:
        return cleaned


def _extract_lineage_numbers(lineage: dict[str, Any]) -> set[str]:
    allowed: set[str] = set()
    # Allow small structural numbers (1..10, years 2020..2030)
    for n in range(0, 15):
        allowed.add(str(n))
    for yr in range(2020, 2031):
        allowed.add(str(yr))

    for item in lineage.get("queries", []):
        for val in item.get("numbers", []):
            allowed.add(_normalize_num(str(val)))
        for row in item.get("rows_preview", []):
            for v in row.values():
                for m in NUMBER_RE.findall(str(v)):
                    allowed.add(_normalize_num(m))
    return allowed


def _boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    al, at, aw, ah = a
    bl, bt, bw, bh = b
    if aw <= 0 or ah <= 0 or bw <= 0 or bh <= 0:
        return False
    return not (al + aw <= bl or bl + bw <= al or at + ah <= bt or bt + bh <= at)


def run_qa_and_autofix(
    *,
    output_path: Path,
    file_type: str,
    lineage: dict[str, Any],
) -> QAResult:
    ft = file_type.lower().lstrip(".")
    auto_fixes: list[str] = []
    warnings: list[str] = []
    allowed_numbers = _extract_lineage_numbers(lineage)
    all_output_text: list[str] = []

    if ft == "pptx":
        prs = Presentation(str(output_path))
        modified = False
        for s_idx, slide in enumerate(prs.slides, start=1):
            boxes: list[tuple[str, tuple[int, int, int, int]]] = []
            for shape in slide.shapes:
                box = (int(shape.left), int(shape.top), int(shape.width), int(shape.height))
                if shape.has_text_frame:
                    txt = shape.text.strip()
                    all_output_text.append(txt)
                    # 1. Check unreplaced placeholders
                    leftover = PLACEHOLDER_RE.findall(txt)
                    if leftover:
                        warnings.append(f"Slide {s_idx}: unreplaced placeholder(s) {leftover}")
                    # 2. Check text overflow heuristic & auto-shrink font
                    w_in = max(1.0, shape.width / 914400.0)
                    h_in = max(0.5, shape.height / 914400.0)
                    capacity = int(w_in * h_in * 42)
                    if len(txt) > capacity and capacity > 40:
                        for para in shape.text_frame.paragraphs:
                            for run in para.runs:
                                run.font.size = Pt(11)
                        shape.text_frame.word_wrap = True
                        modified = True
                        auto_fixes.append(
                            f"Slide {s_idx} ({shape.name}): shrunk font to 11pt to prevent text overflow ({len(txt)} chars)."
                        )
                    if txt:
                        boxes.append((shape.name, box))
                else:
                    boxes.append((shape.name, box))

            # 3. Check overlapping shapes
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    if _boxes_overlap(boxes[i][1], boxes[j][1]):
                        warnings.append(
                            f"Slide {s_idx}: shapes '{boxes[i][0]}' and '{boxes[j][0]}' overlap."
                        )

        if modified:
            prs.save(str(output_path))

    elif ft == "docx":
        doc = Document(str(output_path))
        for p_idx, para in enumerate(doc.paragraphs, start=1):
            txt = para.text.strip()
            all_output_text.append(txt)
            leftover = PLACEHOLDER_RE.findall(txt)
            if leftover:
                warnings.append(f"Paragraph {p_idx}: unreplaced placeholder(s) {leftover}")

    # 4. Lineage number verification
    combined_text = "\n".join(all_output_text)
    unverified_nums: list[str] = []
    for match in NUMBER_RE.findall(combined_text):
        norm = _normalize_num(match)
        if norm not in allowed_numbers and norm not in unverified_nums:
            unverified_nums.append(norm)

    if unverified_nums:
        warnings.append(
            f"Numbers not traced directly to query lineage: {', '.join(unverified_nums[:8])}"
        )

    return QAResult(
        passed=len(warnings) == 0,
        auto_fixes=auto_fixes,
        warnings=warnings,
    )
