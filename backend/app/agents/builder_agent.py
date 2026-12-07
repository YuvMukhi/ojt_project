"""Deterministic PPTX and DOCX report builder with Matplotlib chart rendering and DOCX TOC."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from docx import Document  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Inches as DocxInches  # noqa: E402
from docx.shared import Pt as DocxPt  # noqa: E402
from pptx import Presentation  # noqa: E402
from pptx.util import Pt as PptxPt  # noqa: E402

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def render_chart_png(chart_spec: dict[str, Any] | None) -> bytes | None:
    if not chart_spec:
        return None
    data = chart_spec.get("data") or []
    x_key = chart_spec.get("x_key")
    y_keys = chart_spec.get("y_keys") or []
    if not data or not y_keys:
        return None

    chart_type = chart_spec.get("type", "bar")
    title = chart_spec.get("title", "Chart")[:70]

    fig, ax = plt.subplots(figsize=(6.2, 3.6), dpi=150)
    palette = ["#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444"]

    try:
        labels = [str(row.get(x_key, idx + 1))[:18] for idx, row in enumerate(data[:15])] if x_key else [str(i + 1) for i in range(len(data[:15]))]
        if chart_type == "pie" and len(y_keys) >= 1:
            vals = [max(0.0, float(row.get(y_keys[0], 0) or 0)) for row in data[:8]]
            if sum(vals) > 0:
                ax.pie(vals, labels=labels[: len(vals)], autopct="%1.1f%%", colors=palette)
            else:
                plt.close(fig)
                return None
        elif chart_type == "line":
            for i, yk in enumerate(y_keys[:3]):
                vals = [float(row.get(yk, 0) or 0) for row in data[:15]]
                ax.plot(labels, vals, marker="o", linewidth=2, label=yk, color=palette[i % len(palette)])
            ax.legend(frameon=False)
            ax.tick_params(axis="x", rotation=30, labelsize=8)
            ax.grid(axis="y", linestyle="--", alpha=0.4)
        else:
            vals = [float(row.get(y_keys[0], 0) or 0) for row in data[:12]]
            ax.bar(labels[: len(vals)], vals, color=palette[0], width=0.6)
            ax.tick_params(axis="x", rotation=30, labelsize=8)
            ax.grid(axis="y", linestyle="--", alpha=0.4)
            ax.set_ylabel(y_keys[0])

        ax.set_title(title, fontsize=11, fontweight="bold", pad=10)
        fig.tight_layout()
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150)
        return buf.getvalue()
    finally:
        plt.close(fig)


def _add_docx_toc(doc: Document) -> None:
    """Insert a standard Word Table of Contents field near the top of the document."""
    p = doc.add_paragraph()
    run = p.add_run("Table of Contents")
    run.bold = True
    run.font.size = DocxPt(13)

    p_toc = doc.add_paragraph()
    r = p_toc.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-3" \\h \\z \\u'
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r._r.append(fld_begin)
    r._r.append(instr)
    r._r.append(fld_sep)
    r._r.append(fld_end)


def _lookup_finding(ref: str, findings: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not findings:
        return None
    if ref.startswith("finding_"):
        try:
            idx = int(ref.split("_", 1)[1])
            if 0 <= idx < len(findings):
                return findings[idx]
        except ValueError:
            pass
    return findings[0]


def build_pptx_report(
    template_path: Path,
    output_path: Path,
    mappings: dict[str, str],
    findings: list[dict[str, Any]],
) -> Path:
    prs = Presentation(str(template_path))

    for slide in prs.slides:
        shapes_snapshot = list(slide.shapes)
        for shape in shapes_snapshot:
            if not shape.has_text_frame:
                continue
            text = shape.text
            matches = PLACEHOLDER_RE.findall(text)
            if not matches:
                continue

            # Check if this shape is a chart or table slot
            first_key = matches[0]
            first_lower = first_key.lower()
            if ("chart" in first_lower or "image" in first_lower) and "title" not in first_lower and "takeaway" not in first_lower:
                finding = _lookup_finding(mappings.get(first_key, "finding_0"), findings)
                png = render_chart_png(finding.get("chart_spec") if finding else None)
                left, top, width, height = shape.left, shape.top, shape.width, shape.height
                shape.text_frame.text = ""
                if png:
                    slide.shapes.add_picture(io.BytesIO(png), left, top, width=width, height=height)
                continue

            if "table" in first_lower:
                finding = _lookup_finding(mappings.get(first_key, "finding_0"), findings)
                left, top, width, height = shape.left, shape.top, shape.width, shape.height
                shape.text_frame.text = ""
                if finding and finding.get("columns") and finding.get("rows"):
                    cols = finding["columns"][:6]
                    rows_data = finding["rows"][:8]
                    tbl_shape = slide.shapes.add_table(len(rows_data) + 1, len(cols), left, top, width, height)
                    tbl = tbl_shape.table
                    for c_idx, col_name in enumerate(cols):
                        cell = tbl.cell(0, c_idx)
                        cell.text = str(col_name)
                        for p in cell.text_frame.paragraphs:
                            for r in p.runs:
                                r.font.bold = True
                                r.font.size = PptxPt(10)
                    for r_idx, row in enumerate(rows_data, start=1):
                        for c_idx, col_name in enumerate(cols):
                            cell = tbl.cell(r_idx, c_idx)
                            cell.text = str(row.get(col_name, ""))[:40]
                            for p in cell.text_frame.paragraphs:
                                for r in p.runs:
                                    r.font.size = PptxPt(9)
                continue

            # Regular text placeholder replacement
            new_text = text
            for ph in matches:
                replacement = mappings.get(ph, "")
                new_text = re.sub(r"\{\{\s*" + re.escape(ph) + r"\s*\}\}", replacement, new_text)
            shape.text_frame.text = new_text
            shape.text_frame.word_wrap = True

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return output_path


def build_docx_report(
    template_path: Path,
    output_path: Path,
    mappings: dict[str, str],
    findings: list[dict[str, Any]],
) -> Path:
    doc = Document(str(template_path))

    # Add TOC section at the end of header or append cleanly if not present
    has_toc = any("table of contents" in p.text.lower() for p in doc.paragraphs)
    if not has_toc:
        _add_docx_toc(doc)

    for para in list(doc.paragraphs):
        matches = PLACEHOLDER_RE.findall(para.text)
        if not matches:
            continue

        first_key = matches[0]
        first_lower = first_key.lower()

        if ("chart" in first_lower or "image" in first_lower) and "title" not in first_lower and "takeaway" not in first_lower:
            finding = _lookup_finding(mappings.get(first_key, "finding_0"), findings)
            png = render_chart_png(finding.get("chart_spec") if finding else None)
            para.text = ""
            if png:
                run = para.add_run()
                run.add_picture(io.BytesIO(png), width=DocxInches(5.8))
            continue

        if "table" in first_lower:
            finding = _lookup_finding(mappings.get(first_key, "finding_0"), findings)
            para.text = ""
            if finding and finding.get("columns") and finding.get("rows"):
                cols = finding["columns"][:6]
                rows_data = finding["rows"][:15]
                table = doc.add_table(rows=len(rows_data) + 1, cols=len(cols))
                table.style = "Table Grid"
                for c_idx, col_name in enumerate(cols):
                    cell = table.cell(0, c_idx)
                    cell.text = str(col_name)
                    for r in cell.paragraphs[0].runs:
                        r.bold = True
                for r_idx, row in enumerate(rows_data, start=1):
                    for c_idx, col_name in enumerate(cols):
                        table.cell(r_idx, c_idx).text = str(row.get(col_name, ""))[:60]
            continue

        new_text = para.text
        for ph in matches:
            replacement = mappings.get(ph, "")
            new_text = re.sub(r"\{\{\s*" + re.escape(ph) + r"\s*\}\}", replacement, new_text)
        para.text = new_text

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


def build_report(
    *,
    file_type: str,
    template_path: Path,
    output_path: Path,
    mappings: dict[str, str],
    findings: list[dict[str, Any]],
) -> Path:
    ft = file_type.lower().lstrip(".")
    if ft == "pptx":
        return build_pptx_report(template_path, output_path, mappings, findings)
    if ft == "docx":
        return build_docx_report(template_path, output_path, mappings, findings)
    raise ValueError(f"Unsupported report file type: {file_type}")
