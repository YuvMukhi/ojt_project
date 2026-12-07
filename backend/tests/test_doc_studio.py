from pathlib import Path

from pptx import Presentation

from app.doc_studio.pipeline import DocumentStudioPipeline


def _make_sample_pptx(path: Path, title: str) -> bytes:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[0])
    s1.shapes.title.text = title
    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "{{section_1_title}}"
    if len(s2.placeholders) > 1:
        s2.placeholders[1].text = "{{section_1_summary}}"
    prs.save(str(path))
    return path.read_bytes()


class _OfflineLLM:
    is_configured = False


def test_create_branded_pptx_passes_brand_and_repair_gates(tmp_path: Path):
    pipe = DocumentStudioPipeline(storage_dir=tmp_path, llm=_OfflineLLM())  # type: ignore[arg-type]
    job = pipe.run_workflow(
        workflow="create_pptx",
        prompt="Q4 Workforce & Financial Performance Review\nRevenue grew 18% YoY\nAttrition dropped to 11.4%\nCloud spend optimized by 14%\nNext quarter focus on APAC expansion",
    )
    assert job["status"] == "done"
    assert Path(job["output_path"]).exists()
    assert job["checks"]["brand_gate"]["status"] == "passed"
    assert job["checks"]["opc_repair"]["slides_kept"] >= 3


def test_impersonate_edit_append_and_docx_workflows(tmp_path: Path):
    pipe = DocumentStudioPipeline(storage_dir=tmp_path, llm=_OfflineLLM())  # type: ignore[arg-type]
    tpl_bytes = _make_sample_pptx(tmp_path / "tpl.pptx", "{{report_title}}")
    part_bytes = _make_sample_pptx(tmp_path / "part.pptx", "Appendix Deck")

    # 1. Impersonate
    imp = pipe.run_workflow(
        workflow="impersonate_pptx",
        prompt="Annual Strategy Update",
        primary_file=("tpl.pptx", tpl_bytes),
    )
    assert Path(imp["output_path"]).exists()

    # 2. Edit
    ed = pipe.run_workflow(
        workflow="edit_pptx",
        prompt="Add a slide on Risk Mitigation",
        primary_file=("tpl.pptx", tpl_bytes),
    )
    assert Path(ed["output_path"]).exists()

    # 3. Append
    appended = pipe.run_workflow(
        workflow="append_pptx",
        prompt="Combine base and appendix",
        primary_file=("tpl.pptx", tpl_bytes),
        extra_files=[("part.pptx", part_bytes)],
    )
    assert appended["checks"]["decks_combined"] == 2
    assert Path(appended["output_path"]).exists()

    # 4. DOCX
    doc_job = pipe.run_workflow(
        workflow="create_docx",
        prompt="Board Financial Summary\nEBITDA margin improved to 24%\nOperating costs reduced by 8%",
    )
    assert doc_job["file_type"] == "docx"
    assert Path(doc_job["output_path"]).exists()
