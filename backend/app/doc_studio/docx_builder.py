"""Branded Executive DOCX Report Generator with TOC, callouts, and structured tables."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor


def _add_toc(doc: Document) -> None:
    p = doc.add_paragraph()
    r = p.add_run("Table of Contents")
    r.bold = True
    r.font.size = Pt(13)
    r.font.color.rgb = RGBColor(0x04, 0x6A, 0x38)

    p_toc = doc.add_paragraph()
    run = p_toc.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-3" \\h \\z \\u'
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def build_executive_docx(plan: dict[str, Any], output_path: Path) -> Path:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)

    title = str(plan.get("deck_title") or "Executive Report")
    subtitle = str(plan.get("deck_subtitle") or "Prepared via Office Document Studio")

    h0 = doc.add_heading(title, level=0)
    for run in h0.runs:
        run.font.name = "Calibri"
        run.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

    sub_p = doc.add_paragraph(subtitle)
    sub_p.runs[0].font.color.rgb = RGBColor(0x53, 0x56, 0x5A)

    _add_toc(doc)

    for sec in plan.get("slides", []):
        sec_title = str(sec.get("title", "Section"))
        takeaway = str(sec.get("takeaway", ""))
        points = [str(p) for p in (sec.get("key_points") or []) if str(p).strip()]

        h1 = doc.add_heading(sec_title, level=1)
        for run in h1.runs:
            run.font.name = "Calibri"
            run.font.color.rgb = RGBColor(0x04, 0x6A, 0x38)

        if takeaway:
            p = doc.add_paragraph()
            r = p.add_run(takeaway)
            r.bold = True
            r.font.color.rgb = RGBColor(0x00, 0x7C, 0xB0)

        for pt in points:
            doc.add_paragraph(pt, style="List Bullet")

    # Optional structured table if provided in plan
    table_data = plan.get("table")
    if isinstance(table_data, dict) and table_data.get("columns") and table_data.get("rows"):
        doc.add_heading("Supporting Data", level=1)
        cols = table_data["columns"][:7]
        rows = table_data["rows"][:25]
        tbl = doc.add_table(rows=len(rows) + 1, cols=len(cols))
        tbl.style = "Table Grid"
        for c_i, c_name in enumerate(cols):
            cell = tbl.cell(0, c_i)
            cell.text = str(c_name)
            for r in cell.paragraphs[0].runs:
                r.bold = True
        for r_i, row in enumerate(rows, start=1):
            for c_i, c_name in enumerate(cols):
                tbl.cell(r_i, c_i).text = str(row.get(c_name, ""))[:60]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path
