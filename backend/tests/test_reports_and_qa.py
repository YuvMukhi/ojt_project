from pathlib import Path

from docx import Document
from pptx import Presentation
from pptx.util import Inches

from app.agents.builder_agent import build_report
from app.agents.qa_agent import run_qa_and_autofix
from app.agents.template_analyst import analyze_template


def test_pptx_template_analysis_build_and_qa(tmp_path: Path):
    tpl_path = tmp_path / "tpl.pptx"
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    s1.shapes.title.text = "{{report_title}}"
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "{{chart_title}}"
    tb = s2.shapes.add_textbox(Inches(0.5), Inches(1.8), Inches(4.0), Inches(3.5))
    tb.text_frame.text = "{{summary}}"
    ch = s2.shapes.add_textbox(Inches(5.0), Inches(1.8), Inches(4.0), Inches(3.5))
    ch.text_frame.text = "{{chart_1}}"
    prs.save(str(tpl_path))

    analysis = analyze_template(tpl_path, "pptx")
    assert analysis["slide_count"] == 2
    names = {p["name"] for p in analysis["placeholders"]}
    assert {"report_title", "chart_title", "summary", "chart_1"}.issubset(names)

    out_path = tmp_path / "out.pptx"
    findings = [
        {
            "question": "Headcount by department",
            "answer": "Engineering leads with 42 employees and Sales has 28.",
            "columns": ["department_code", "cnt"],
            "rows": [{"department_code": "engineering", "cnt": 42}, {"department_code": "sales", "cnt": 28}],
            "chart_spec": {
                "type": "bar",
                "title": "Headcount by Department",
                "x_key": "department_code",
                "y_keys": ["cnt"],
                "data": [{"department_code": "engineering", "cnt": 42}, {"department_code": "sales", "cnt": 28}],
            },
        }
    ]
    mappings = {
        "report_title": "Q4 Workforce Overview",
        "chart_title": "Headcount Breakdown",
        "summary": "Engineering has 42 employees and Sales has 28 employees.",
        "chart_1": "finding_0",
    }
    build_report(file_type="pptx", template_path=tpl_path, output_path=out_path, mappings=mappings, findings=findings)
    assert out_path.exists() and out_path.stat().st_size > 1000

    lineage = {"queries": [{"numbers": ["42", "28"], "rows_preview": findings[0]["rows"]}]}
    qa = run_qa_and_autofix(output_path=out_path, file_type="pptx", lineage=lineage)
    assert qa.passed is True


def test_docx_template_build_and_qa_catches_unverified_number(tmp_path: Path):
    tpl_path = tmp_path / "tpl.docx"
    doc = Document()
    doc.add_heading("{{report_title}}", level=0)
    doc.add_paragraph("{{summary}}")
    doc.add_paragraph("{{table_1}}")
    doc.save(str(tpl_path))

    analysis = analyze_template(tpl_path, "docx")
    assert analysis["file_type"] == "docx"

    out_path = tmp_path / "out.docx"
    findings = [
        {
            "question": "Expense totals",
            "answer": "Total spend is 50000.",
            "columns": ["department_code", "total"],
            "rows": [{"department_code": "finance", "total": 50000}],
            "chart_spec": None,
        }
    ]
    mappings = {
        "report_title": "Finance Brief",
        "summary": "Total spend is 50000, while an invented number 987654 appeared.",
        "table_1": "finding_0",
    }
    build_report(file_type="docx", template_path=tpl_path, output_path=out_path, mappings=mappings, findings=findings)
    assert out_path.exists()

    lineage = {"queries": [{"numbers": ["50000"], "rows_preview": findings[0]["rows"]}]}
    qa = run_qa_and_autofix(output_path=out_path, file_type="docx", lineage=lineage)
    assert qa.passed is False
    assert any("987654" in w for w in qa.warnings)
