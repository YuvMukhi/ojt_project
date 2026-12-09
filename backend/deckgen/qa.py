"""Step 5: quality check (single pass, report only).

Re-render with LibreOffice, run deterministic checks, review each slide with the vision QA agent and the
whole deck with the deck QA agent, then print the scores and feedback. Nothing is changed or re-generated.
"""

import json
import re
from pathlib import Path

from pptx import Presentation

from deckgen import fonts
from deckgen.agents.base import AgentSpec, AzureAgents
from deckgen.config import settings
from deckgen.log import get_logger
from deckgen.render import render_slides
from deckgen.schemas import (DeckReview, DeterministicIssue, QAReport, ShapeProfile, SlidePlan, SlideReview,
                             TemplateProfile)

log = get_logger(__name__)

LEFTOVER = re.compile(r"click to (add|edit)|lorem ipsum|dummy text|insert (your )?(text|title)|to edit, click view",
                      re.IGNORECASE)
HEADLINE_ROLES = {"title", "subtitle", "heading", "label"}
BLOCKING = {"overflow", "leftover_text", "empty_slot"}

SLIDE_QA_INSTRUCTIONS = """
You are a meticulous presentation QA reviewer at a top consulting firm.

For ONE slide you receive: Image 1 = the generated slide, Image 2 = the original template design it was
built from, the text that was placed in each shape with its capacity, and issues already found by
automatic checks (measured overflow, leftover template text, empty slots, awkward breaks).

Check the generated slide for:
  - overflow: text running outside its box/shape or off the slide, clipped text, text over graphics
  - overlap: text colliding with other text or shapes in a way the template did not intend
  - awkward_line_break: a single orphan word on the last line of a heading/label, a label wrapping to two
    lines where the design expects one, unbalanced column lengths
  - empty_slot: a box/area of the design left visibly empty
  - leftover_text: any template sample text or old content still visible
  - content_mismatch: content that does not fit the design's meaning (e.g. non-sequential items in a process)
  - low_contrast, repetition, other visual problems
Confirm or dismiss each automatic issue by looking at the image.

score: 0-10 (10 = indistinguishable from a designer-made slide). passed = score >= 8 and no high severity issue.
feedback: concrete, actionable instructions, per shape id where possible
(e.g. "#14: shorten to 4 bullets of max 60 chars", "#21: heading must fit one line, max 22 chars").
Return the slide_number you were given.
""".strip()

DECK_QA_INSTRUCTIONS = """
You review a complete generated presentation (given as the text of each slide in order plus per-slide QA).
Judge the storyline flow, logical order, consistency of terminology, tense, capitalisation and tone,
repetition across slides, and whether the deck reads as one coherent executive presentation.
overall_score: 0-100 combining visual quality (per-slide scores) and storyline quality.
""".strip()


def slide_qa_spec() -> AgentSpec:
    return AgentSpec(key="slide-qa", instructions=SLIDE_QA_INSTRUCTIONS, output_model=SlideReview)


def deck_qa_spec() -> AgentSpec:
    return AgentSpec(key="deck-qa", instructions=DECK_QA_INSTRUCTIONS, output_model=DeckReview)


# ----------------------------------------------------------------------
# Deterministic checks
# ----------------------------------------------------------------------

def _measured_lines(shape: ShapeProfile, paragraphs) -> int:
    width = shape.capacity.usable_width_pt
    dominant = max(shape.paragraphs, key=lambda p: len(p.text))
    autofit_scale = shape.capacity.font_size_pt / max(0.1, dominant.font_size_pt)
    lines = 0
    for para in paragraphs:
        proto = shape.paragraphs[min(para.style_ref, len(shape.paragraphs) - 1)]
        size = proto.font_size_pt * autofit_scale
        lines += len(fonts.wrap_lines(para.text, proto.font_name, size, width, proto.bold, proto.italic))
    return lines


def _all_texts(slide) -> list[tuple[int, str]]:
    found = []

    def walk(shapes):
        for shape in shapes:
            if shape.shape_type is not None and shape.shape_type.name == "GROUP":
                walk(shape.shapes)
                continue
            if shape.has_text_frame:
                found.append((shape.shape_id, shape.text_frame.text))
            if getattr(shape, "has_table", False) and shape.has_table:
                found.extend((shape.shape_id, c.text) for row in shape.table.rows for c in row.cells)

    walk(slide.shapes)
    return found


def deterministic_checks(draft: Path, profile: TemplateProfile, plan: SlidePlan) -> list[DeterministicIssue]:
    prs = Presentation(str(draft))
    by_index = {s.index: s for s in profile.slides}
    issues: list[DeterministicIssue] = []

    for planned, slide in zip(plan.slides, prs.slides):
        n = planned.position
        sp = by_index[planned.template_slide_index]
        shapes = {s.shape_id: s for s in sp.shapes}
        removed = set(planned.fill.remove_shape_ids)

        # capacity / overflow / awkward breaks
        for tf in planned.fill.text_fills:
            shape = shapes[tf.shape_id]
            cap = shape.capacity
            chars = sum(len(p.text) for p in tf.paragraphs)
            lines = _measured_lines(shape, tf.paragraphs)
            if chars > cap.max_chars:
                issues.append(DeterministicIssue(slide_number=n, shape_id=tf.shape_id, issue_type="overflow",
                                                 detail=f"{chars} chars > capacity {cap.max_chars}"))
            if lines > cap.max_lines:
                where = "grows into the shape below" if cap.grows_with_text else "overflows its box"
                issues.append(DeterministicIssue(slide_number=n, shape_id=tf.shape_id, issue_type="overflow",
                                                 detail=f"needs {lines} lines > {cap.max_lines} available ({where})"))
            if cap.single_line and lines > len(tf.paragraphs):
                issues.append(DeterministicIssue(slide_number=n, shape_id=tf.shape_id, issue_type="overflow",
                                                 detail="single-line slot wraps to multiple lines"))
            if shape.role in HEADLINE_ROLES:
                for para in tf.paragraphs:
                    proto = shape.paragraphs[min(para.style_ref, len(shape.paragraphs) - 1)]
                    wrapped = fonts.wrap_lines(para.text, proto.font_name, proto.font_size_pt,
                                               cap.usable_width_pt, proto.bold, proto.italic)
                    if len(wrapped) > 1 and len(wrapped[-1].split()) == 1:
                        issues.append(DeterministicIssue(slide_number=n, shape_id=tf.shape_id,
                                                         issue_type="awkward_line_break",
                                                         detail=f"orphan word '{wrapped[-1]}' on last line"))

        # leftover template text + empty slots
        texts = dict(_all_texts(slide))
        for shape_id, text in _all_texts(slide):
            if LEFTOVER.search(text):
                issues.append(DeterministicIssue(slide_number=n, shape_id=shape_id, issue_type="leftover_text",
                                                 detail=f"template sample text remains: {text[:60]!r}"))
        for shape in sp.shapes:
            if shape.cls != "content" or shape.shape_id in removed or not shape.paragraphs:
                continue
            now = texts.get(shape.shape_id, "").strip()
            if not now:
                issues.append(DeterministicIssue(slide_number=n, shape_id=shape.shape_id, issue_type="empty_slot",
                                                 detail=f"content slot ({shape.role}) is empty"))
            elif shape.text.strip() and now == shape.text.strip():
                issues.append(DeterministicIssue(slide_number=n, shape_id=shape.shape_id, issue_type="leftover_text",
                                                 detail="original template text unchanged"))

    log.info("Deterministic checks: %d issues (%s)", len(issues),
             {t: sum(1 for i in issues if i.issue_type == t) for t in {i.issue_type for i in issues}})
    return issues


# ----------------------------------------------------------------------
# Agent review
# ----------------------------------------------------------------------

def _fill_summary(planned, sp) -> list[dict]:
    shapes = {s.shape_id: s for s in sp.shapes}
    out = []
    for tf in planned.fill.text_fills:
        cap = shapes[tf.shape_id].capacity
        out.append({"shape_id": tf.shape_id, "role": shapes[tf.shape_id].role,
                    "text": [p.text for p in tf.paragraphs],
                    "max_chars": cap.max_chars, "max_lines": cap.max_lines, "single_line": cap.single_line})
    for tb in planned.fill.table_fills:
        out.append({"shape_id": tb.shape_id, "table_rows": len(tb.rows)})
    return out


def review_deck(agents: AzureAgents, draft: Path, profile: TemplateProfile, plan: SlidePlan,
                work_dir: Path) -> QAReport:
    log.info("QA on %s", draft.name)
    pngs = render_slides(draft, work_dir / "qa", settings.render_width_px)
    det = deterministic_checks(draft, profile, plan)
    by_index = {s.index: s for s in profile.slides}
    spec = slide_qa_spec()

    reviews: list[SlideReview] = []
    for planned, png in zip(plan.slides, pngs):
        sp = by_index[planned.template_slide_index]
        found = [i.model_dump() for i in det if i.slide_number == planned.position]
        prompt = (
            f"slide_number: {planned.position}\n"
            f"TEMPLATE DESIGN: {sp.analysis.category} - {sp.analysis.purpose}\n"
            f"PLACED TEXT:\n{json.dumps(_fill_summary(planned, sp), ensure_ascii=False)}\n"
            f"AUTOMATIC CHECK ISSUES:\n{json.dumps(found, ensure_ascii=False)}"
        )
        images = [png] + ([Path(sp.render_png)] if sp.render_png and Path(sp.render_png).is_file() else [])
        result = agents.run(spec, prompt, images, label=f"pos {planned.position}")
        blocking = [i for i in det if i.slide_number == planned.position and i.issue_type in BLOCKING]
        result.slide_number = planned.position
        result.passed = result.passed and not blocking
        reviews.append(result)

    prs = Presentation(str(draft))
    deck_text = [{"slide": i + 1, "text": [t for _, t in _all_texts(s) if t.strip()]} for i, s in enumerate(prs.slides)]
    deck_prompt = (
        f"DECK TEXT:\n{json.dumps(deck_text, ensure_ascii=False)}\n\n"
        f"PER-SLIDE QA:\n{json.dumps([{'slide': r.slide_number, 'score': r.score, 'feedback': r.feedback} for r in reviews], ensure_ascii=False)}"
    )
    deck = agents.run(deck_qa_spec(), deck_prompt, label="deck review")

    report = QAReport(overall_score=deck.overall_score, slides=reviews, deck=deck, deterministic_issues=det)
    path = work_dir / "qa_report.json"
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    log.info("QA report saved: %s", path)
    return report


def print_report(report: QAReport) -> None:
    """Prints the overall score, slide-by-slide scores, feedback and issues."""
    line = "=" * 100
    print(f"\n{line}\nQUALITY REPORT\n{line}")
    print(f"Overall score : {report.overall_score:.0f} / 100")
    print(f"Slides passed : {sum(r.passed for r in report.slides)} / {len(report.slides)}")
    print(f"Deck summary  : {report.deck.summary}")
    print(f"Flow feedback : {report.deck.flow_feedback}")
    for issue in report.deck.consistency_issues:
        print(f"  - consistency: {issue}")

    for review in report.slides:
        status = "PASS" if review.passed else "FAIL"
        print(f"\n--- Slide {review.slide_number:>2} | score {review.score:4.1f}/10 | {status}")
        if review.feedback:
            print(f"    Feedback: {review.feedback}")
        for issue in review.issues:
            target = f"#{issue.shape_id}" if issue.shape_id is not None else "slide"
            print(f"    [{issue.severity:<6}] {issue.issue_type:<18} {target:<6} {issue.detail}")
        for issue in (i for i in report.deterministic_issues if i.slide_number == review.slide_number):
            target = f"#{issue.shape_id}" if issue.shape_id is not None else "slide"
            print(f"    [check ] {issue.issue_type:<18} {target:<6} {issue.detail}")
    print(line)
