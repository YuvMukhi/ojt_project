"""Unified Document Studio Pipeline Orchestrator (powered by updated pptx prod's real deckgen engine).

Workflows:
  1. create_pptx      — Multi-agent deckgen pipeline (Content Writer -> Deck Planner -> Slot Mapper
                        -> OOXML Slide Cloning Engine using constants/static_slides.pptx +
                        deckgen/constant/constant_template.json -> Blank-Slide Repair -> OPC Repair)
  2. impersonate_pptx — Structural Template Profiler + Constant Library Merge -> Content Writer ->
                        Deck Planner -> Slot Mapper -> OOXML Engine -> OPC Repair
  3. edit_pptx        — Update referenced slides & add new slides to existing .pptx + OPC Repair
  4. append_pptx      — Combine base .pptx + part .pptx decks cleanly + OPC Repair
  5. create_docx      — Generate executive DOCX report with TOC, styled headings, takeaways & tables
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from docx import Document as DocxDocument
from pptx import Presentation

from app.config import get_settings
from app.doc_studio.core.pptx_brand import validate_deck_brand
from app.doc_studio.core.pptx_quality import VALID_DIAGRAM_TYPES, validate_layout_variety
from app.doc_studio.core.pptx_repair import repair_pptx
from app.doc_studio.deck_builder import (
    append_pptx_decks,
    build_branded_deck,
    edit_existing_pptx,
    impersonate_template_pptx,
)
from app.doc_studio.docx_builder import build_executive_docx
from app.llm_client import GroqClient

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

STATIC_SLIDES_PPTX = BACKEND_ROOT / "constants" / "static_slides.pptx"
CONSTANT_TEMPLATE_JSON = BACKEND_ROOT / "deckgen" / "constant" / "constant_template.json"

DIAGRAM_CYCLE = [
    "card_row",
    "two_column_compare",
    "stat_callout",
    "timeline_horizontal",
    "tier_stack",
    "matrix_grid",
]

PLANNER_SYSTEM_PROMPT = f"""You are a senior management consulting presentation architect.
Convert the user's brief / source content into a structured slide plan JSON.
Return JSON ONLY with this exact schema:
{{
  "deck_title": "<concise executive title>",
  "deck_subtitle": "<1-line subtitle>",
  "slides": [
    {{
      "title": "<action-oriented slide title>",
      "takeaway": "<1-sentence executive takeaway>",
      "diagram_type": "<one of: {', '.join(sorted(VALID_DIAGRAM_TYPES - {'title_only', 'half_bleed_image'}))}>",
      "key_points": ["<concise point 1>", "<concise point 2>", "<concise point 3>"]
    }}
  ]
}}
Rules:
1. Create 4 to 6 rich, substantive sections unless the user asks for a specific count.
2. Vary diagram_type across slides — never use the same diagram_type on more than 2 consecutive slides.
3. Keep each key_point crisp, factual, and data-rich."""

EDITOR_SYSTEM_PROMPT = """You are a presentation editor.
Given the current slide outline of an existing PPTX deck and the user's edit instructions,
return JSON ONLY:
{
  "edits": [{"slide_number": 2, "title": "<new title or empty>", "body_points": ["<point 1>", "<point 2>"]}],
  "new_slides": [{"title": "...", "takeaway": "...", "diagram_type": "card_row", "key_points": ["..."]}]
}
Only include slides in 'edits' that the user wants changed. Put any brand-new topics in 'new_slides'."""


def extract_text_from_source(filename: str, content: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext in (".md", ".txt", ".csv", ".json"):
        return content.decode("utf-8", errors="ignore")[:16000]
    if ext == ".docx":
        import io
        doc = DocxDocument(io.BytesIO(content))
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())[:16000]
    if ext == ".pptx":
        import io
        prs = Presentation(io.BytesIO(content))
        parts = []
        for i, s in enumerate(prs.slides, start=1):
            texts = [sh.text.strip() for sh in s.shapes if sh.has_text_frame and sh.text.strip()]
            parts.append(f"Slide {i}: " + " | ".join(texts))
        return "\n".join(parts)[:16000]
    return ""


def _enforce_varied_diagrams(plan: dict[str, Any]) -> dict[str, Any]:
    slides = plan.get("slides") or []
    for idx, sl in enumerate(slides):
        if sl.get("diagram_type") not in VALID_DIAGRAM_TYPES or sl.get("diagram_type") == "title_only":
            sl["diagram_type"] = DIAGRAM_CYCLE[idx % len(DIAGRAM_CYCLE)]
    try:
        validate_layout_variety(plan)
    except ValueError:
        for idx, sl in enumerate(slides):
            sl["diagram_type"] = DIAGRAM_CYCLE[idx % len(DIAGRAM_CYCLE)]
    return plan


def _fallback_plan(prompt: str, source_text: str) -> dict[str, Any]:
    lines = [ln.strip("-•# ") for ln in (source_text or prompt).splitlines() if ln.strip()]
    title = (prompt.splitlines()[0] if prompt else "Executive Presentation")[:75]
    chunks = [lines[i : i + 3] for i in range(0, min(len(lines), 12), 3)] or [[prompt]]
    slides = []
    for idx, chunk in enumerate(chunks[:4]):
        slides.append(
            {
                "title": chunk[0][:70] if chunk else f"Section {idx + 1}",
                "takeaway": f"Key findings for section {idx + 1}.",
                "diagram_type": DIAGRAM_CYCLE[idx % len(DIAGRAM_CYCLE)],
                "key_points": chunk,
            }
        )
    return {"deck_title": title, "deck_subtitle": "Prepared via Document Studio", "slides": slides}


def _run_deckgen_multi_agent(
    *,
    content_md: str,
    template_path: Path,
    work_dir: Path,
    output_path: Path,
    preprofiled_json: Path | None = None,
    merge_constants: bool = False,
) -> dict[str, Any]:
    """Execute the real updated-pptx-prod multi-agent deckgen pipeline on Groq.

    Agents invoked:
      1. Template Analyst (when profiling a custom user template)
      2. Content Writer Agent -> content.json + ensure_sections + split_dense_slides
      3. Deck Planner Agent + Slot Mapper Agent -> slide_plan.json
      4. Deterministic OOXML Slide-Cloning Engine (engine.build_deck) + Blank-Slide Repair
    """
    from deckgen.agents.base import AzureAgents
    from deckgen.agents.content_agent import generate_content
    from deckgen.agents.planner import build_plan, repair_blank_slides
    from deckgen.agents.template_analyst import analyze_template
    from deckgen.bodyregion import add_body_regions
    from deckgen.catalog import protect_image_placeholders
    from deckgen.constant_library import merge_constant_designs
    from deckgen.cover import resolve_closing, resolve_cover
    from deckgen.deck_checks import find_blank_slides
    from deckgen.engine import build_deck
    from deckgen.extract import extract_content
    from deckgen.profiler import inspect_template
    from deckgen.schemas import TemplateProfile
    from deckgen.sections import (
        ensure_sections,
        report_empty_slides,
        resolve_section_designs,
        split_dense_slides,
    )

    src_md_path = work_dir / "input_source.md"
    src_md_path.write_text(content_md, encoding="utf-8")

    agents = AzureAgents()
    try:
        document = extract_content(src_md_path, work_dir)

        if preprofiled_json is not None and preprofiled_json.is_file():
            profile = TemplateProfile.model_validate_json(preprofiled_json.read_text(encoding="utf-8"))
            # Trim duplicate content designs so catalog stays compact for Groq free-tier TPM limits
            # while keeping cover, agenda, section dividers, closing, and diverse content layouts.
            kept_slides = []
            seen_cats: dict[str, int] = {}
            for s in profile.slides:
                cat = s.analysis.category if s.analysis else "other"
                is_structural = s.index in (1, 2, 21) or cat in ("cover", "agenda", "section", "closing")
                if is_structural or seen_cats.get(cat, 0) < 1:
                    kept_slides.append(s)
                    if not is_structural:
                        seen_cats[cat] = seen_cats.get(cat, 0) + 1
            profile.slides = kept_slides[:14]
        else:
            profile = inspect_template(template_path)
            analyze_template(agents, profile)
            (work_dir / "template_profile.json").write_text(profile.model_dump_json(indent=2), encoding="utf-8")

        protect_image_placeholders(profile)
        resolve_cover(profile, template_path)
        resolve_closing(profile)
        resolve_section_designs(profile)
        if merge_constants:
            merge_constant_designs(profile, template_path)
        add_body_regions(profile, template_path)

        content = generate_content(agents, profile, document, work_dir)
        content = report_empty_slides(content)
        content = ensure_sections(content, document)
        content = split_dense_slides(content)
        (work_dir / "content.json").write_text(content.model_dump_json(indent=2), encoding="utf-8")

        plan = build_plan(agents, profile, content, work_dir)
        deck = build_deck(template_path, profile, plan, output_path)

        blanks = find_blank_slides(deck, profile, plan, content)
        repaired_blanks = 0
        if blanks:
            repaired_blanks = len(blanks)
            plan = repair_blank_slides(plan, blanks, profile, content)
            (work_dir / "slide_plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
            deck = build_deck(template_path, profile, plan, output_path)

        return {
            "engine": "deckgen_multi_agent",
            "sections": len(document.sections),
            "planned_slides": len(plan.slides),
            "blank_slides_repaired": repaired_blanks,
            "used_static_json": preprofiled_json is not None or merge_constants,
        }
    finally:
        agents.close()


class DocumentStudioPipeline:
    def __init__(self, storage_dir: Path | None = None, llm: GroqClient | None = None) -> None:
        self.base_dir = (storage_dir or get_settings().storage_dir) / "studio"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_file = self.base_dir / "jobs.json"
        self.llm = llm or GroqClient()

    def _load_jobs(self) -> list[dict[str, Any]]:
        if not self.jobs_file.exists():
            return []
        try:
            return json.loads(self.jobs_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save_jobs(self, jobs: list[dict[str, Any]]) -> None:
        self.jobs_file.write_text(json.dumps(jobs, indent=2), encoding="utf-8")

    def list_jobs(self) -> list[dict[str, Any]]:
        return self._load_jobs()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return next((j for j in self._load_jobs() if j["id"] == job_id), None)

    def _plan_content(self, prompt: str, source_text: str = "") -> dict[str, Any]:
        combined = f"REQUEST:\n{prompt}"
        if source_text:
            combined += f"\n\nSOURCE CONTENT:\n{source_text[:10000]}"
        if self.llm.is_configured:
            try:
                res = self.llm.generate_json(system_prompt=PLANNER_SYSTEM_PROMPT, user_prompt=combined)
                if res.data.get("slides"):
                    return _enforce_varied_diagrams(res.data)
            except Exception:
                pass
        return _enforce_varied_diagrams(_fallback_plan(prompt, source_text))

    def run_workflow(
        self,
        *,
        workflow: str,
        prompt: str,
        primary_file: tuple[str, bytes] | None = None,
        extra_files: list[tuple[str, bytes]] | None = None,
    ) -> dict[str, Any]:
        job_id = str(uuid4())[:10]
        work_dir = self.base_dir / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        extra_files = extra_files or []

        checks: dict[str, Any] = {}
        ext = "docx" if workflow == "create_docx" else "pptx"
        raw_out = work_dir / f"output.{ext}"
        final_out = raw_out

        if workflow == "create_pptx":
            src_text = extract_text_from_source(*primary_file) if primary_file else ""
            combined_md = f"{prompt}\n\n{src_text}".strip()

            used_deckgen = False
            if self.llm.is_configured and STATIC_SLIDES_PPTX.is_file() and CONSTANT_TEMPLATE_JSON.is_file():
                try:
                    dg_meta = _run_deckgen_multi_agent(
                        content_md=combined_md,
                        template_path=STATIC_SLIDES_PPTX,
                        work_dir=work_dir,
                        output_path=raw_out,
                        preprofiled_json=CONSTANT_TEMPLATE_JSON,
                        merge_constants=False,
                    )
                    checks["deckgen"] = dg_meta
                    used_deckgen = True
                except Exception as exc:
                    checks["deckgen_fallback_reason"] = str(exc)[:240]

            if not used_deckgen:
                plan = self._plan_content(prompt, src_text)
                checks["layout_variety"] = validate_layout_variety(plan)
                build_branded_deck(plan, raw_out)

            repaired_path = work_dir / "output_repaired.pptx"
            rep = repair_pptx(str(raw_out), str(repaired_path))
            final_out = repaired_path if repaired_path.exists() else raw_out
            checks["opc_repair"] = {
                "slides_kept": rep.slides_kept,
                "slides_removed": rep.slides_removed,
                "fixes": len(rep.issues),
            }
            try:
                checks["brand_gate"] = validate_deck_brand(final_out)
            except ValueError as brand_err:
                checks["brand_gate"] = {"status": "advisory", "detail": str(brand_err)[:200]}
            checks["slide_count"] = rep.slides_kept

        elif workflow == "impersonate_pptx":
            if primary_file is None:
                raise ValueError("Template Impersonator requires a .pptx template file.")
            tpl_path = work_dir / "template.pptx"
            tpl_path.write_bytes(primary_file[1])
            src_text = "\n\n".join(extract_text_from_source(fn, data) for fn, data in extra_files)
            combined_md = f"{prompt}\n\n{src_text}".strip()

            used_deckgen = False
            if self.llm.is_configured:
                try:
                    dg_meta = _run_deckgen_multi_agent(
                        content_md=combined_md,
                        template_path=tpl_path,
                        work_dir=work_dir,
                        output_path=raw_out,
                        preprofiled_json=None,
                        merge_constants=STATIC_SLIDES_PPTX.is_file() and CONSTANT_TEMPLATE_JSON.is_file(),
                    )
                    checks["deckgen"] = dg_meta
                    used_deckgen = True
                except Exception as exc:
                    checks["deckgen_fallback_reason"] = str(exc)[:240]

            if not used_deckgen:
                plan = self._plan_content(prompt, src_text)
                impersonate_template_pptx(tpl_path, plan, raw_out)

            repaired_path = work_dir / "output_repaired.pptx"
            rep = repair_pptx(str(raw_out), str(repaired_path))
            final_out = repaired_path if repaired_path.exists() else raw_out
            checks["opc_repair"] = {"slides_kept": rep.slides_kept, "fixes": len(rep.issues)}
            checks["slide_count"] = rep.slides_kept

        elif workflow == "edit_pptx":
            if primary_file is None:
                raise ValueError("Deck Editor requires an existing .pptx deck to edit.")
            src_path = work_dir / "source.pptx"
            src_path.write_bytes(primary_file[1])
            outline = extract_text_from_source(primary_file[0], primary_file[1])
            edits: list[dict[str, Any]] = []
            new_slides: list[dict[str, Any]] = []
            if self.llm.is_configured:
                res = self.llm.generate_json(
                    system_prompt=EDITOR_SYSTEM_PROMPT,
                    user_prompt=f"CURRENT DECK OUTLINE:\n{outline}\n\nEDIT INSTRUCTIONS:\n{prompt}",
                )
                edits = res.data.get("edits", []) or []
                new_slides = res.data.get("new_slides", []) or []
            else:
                new_slides = _fallback_plan(prompt, "")["slides"][:1]
            edit_existing_pptx(src_path, edits, new_slides, raw_out)
            repaired_path = work_dir / "output_repaired.pptx"
            rep = repair_pptx(str(raw_out), str(repaired_path))
            final_out = repaired_path if repaired_path.exists() else raw_out
            checks["edits_applied"] = len(edits)
            checks["slides_added"] = len(new_slides)
            checks["opc_repair"] = {"slides_kept": rep.slides_kept, "fixes": len(rep.issues)}

        elif workflow == "append_pptx":
            if primary_file is None or not extra_files:
                raise ValueError("Deck Appender requires a base .pptx deck and at least one part .pptx deck.")
            base_path = work_dir / "base.pptx"
            base_path.write_bytes(primary_file[1])
            part_paths: list[Path] = []
            for idx, (_, data) in enumerate(extra_files):
                pp = work_dir / f"part_{idx}.pptx"
                pp.write_bytes(data)
                part_paths.append(pp)
            append_pptx_decks(base_path, part_paths, raw_out)
            repaired_path = work_dir / "output_repaired.pptx"
            rep = repair_pptx(str(raw_out), str(repaired_path))
            final_out = repaired_path if repaired_path.exists() else raw_out
            checks["decks_combined"] = 1 + len(part_paths)
            checks["opc_repair"] = {"slides_kept": rep.slides_kept, "fixes": len(rep.issues)}

        elif workflow == "create_docx":
            src_text = extract_text_from_source(*primary_file) if primary_file else ""
            plan = self._plan_content(prompt, src_text)
            build_executive_docx(plan, final_out)
            checks["sections_created"] = len(plan.get("slides", []))

        else:
            raise ValueError(f"Unknown workflow: {workflow}")

        record = {
            "id": job_id,
            "workflow": workflow,
            "prompt": prompt[:300],
            "file_type": ext,
            "output_path": str(final_out),
            "filename": f"{workflow}-{job_id}.{ext}",
            "status": "done",
            "checks": checks,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        jobs = self._load_jobs()
        jobs.insert(0, record)
        self._save_jobs(jobs[:50])
        return record
