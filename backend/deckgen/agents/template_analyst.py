"""Template analyst agent: classifies every shape on a slide and describes what the slide is for."""

import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from deckgen.agents.base import AgentSpec, AzureAgents

from deckgen.config import settings

from deckgen.log import get_logger

from deckgen.catalog import is_image_placeholder
from deckgen.schemas import ShapeProfile, SlideAnalysis, SlideAnalysisInfo, SlideProfile, TemplateProfile

log = get_logger(__name__)

INSTRUCTIONS = """
You are a senior presentation designer reverse-engineering a PowerPoint template so an automated system
can refill it with NEW content while keeping the design exactly as it is.

You receive, for ONE slide:
  1. A rendered image of the slide.
  2. The same image with every relevant shape outlined and tagged "#<shape_id>" (set-of-marks).
  3. A JSON list of those shapes: id, kind, placeholder type, position/size in % of the slide, current text,
     paragraph formatting and computed text capacity.
  4. Deck context: an outline of all slides and texts that repeat across many slides.

The current text can be ANYTHING: lorem ipsum, "This is dummy text", "Click to add title", or real content
from an old presentation. Never decide based on whether the wording looks like a placeholder.

Classify EVERY listed shape with `cls`:
  - content      : text/visual about the topic that must change for a new presentation (titles, headings,
                   bodies, bullets, labels, KPI values, captions, table/chart data, topic photos).
  - ordinal      : position markers that encode sequence only (1, 2, 3 / 01-04 / Step 1 / Phase A / A-D).
  - fixed        : design or brand text that must stay (taglines, logos as text, legend words baked into a graphic,
                   "Confidential", decorative labels inside icons).
  - master_field : footer / presentation-title / date / slide-number style fields.
  - decorative   : pictures or icons that are pure decoration (backgrounds, icons, brand marks).
Rules for deciding:
  - Placeholder type title/subtitle/body => content. footer/date/slide number => master_field.
  - Siblings in a repeating structure with an arithmetic pattern (01,02,03 / 1-4 / A-D) => ordinal.
  - Text repeated identically on many slides of the deck => fixed.
  - Text inside a small graphic element (inside an icon, an axis or legend) leans fixed.
  - IMAGE / PHOTO PLACEHOLDERS: a shape whose text only tells the template user to put a picture there
    ("Photo", "Replace with image", "Client specific image to be used", "Insert logo", "[Headshot]", or any
    similar wording - it varies between templates), typically a small circle/box where a photo goes, is NOT
    text content: classify it fixed with role picture. The pipeline has no image generation, so it must stay.
  - WHEN UNSURE BETWEEN content AND fixed, CHOOSE content and lower the confidence. Leaving old text behind
    can leak another client's information; overwriting a label is a much smaller error.

Group repeating structures into items: `item_index` is the 0-based position of the item in the natural
reading order of THIS design (columns left->right, rows top->bottom, numbered sequences by their numbers,
radial/clock layouts clockwise from the top-left, arrows following the arrow direction).
Shapes that are not part of a repeating item get item_index null.

Assign `role` per shape: title, subtitle, heading (item heading), body, bullets, label (very short tag,
usually single line), caption, number (ordinal), kpi_value, quote, table, chart, picture, other.

Slide level fields:
  - purpose: one sentence on what this design communicates (e.g. "Five pillars supporting one overarching theme").
  - category: e.g. cover, agenda, section divider, text, list, process, timeline, comparison, pillars, cards,
    radial, kpi, table, chart, quote, image, closing, library-index, instructions.
  - best_for: 3-6 concrete uses.
  - background: dark | light | mixed (look at the image).
  - has_title: whether the slide has a title slot.
  - item_count: number of repeating items (0 if none).
  - items_removable: true only if deleting one item would NOT break the design (bullets in a list: yes;
    a pillar of a house, a segment of a circle, a numbered arrow of a fixed process: no).
  - reading_order: describe the order you used.
  - icon_meanings: meaning of each icon in item order (empty if none).
  - exclude: true for slides that must never appear in a generated deck: an index/contents page of the
    template LIBRARY itself, instructions to the template user, usage notes, colour palettes, icon libraries.
    A normal agenda slide designed to be filled is NOT excluded. A COVER / TITLE slide is NEVER excluded,
    even when it carries a template note such as "NOTE: Please update Month and Year on Title Slide" -
    its category is "cover" and the note box itself is cls fixed.
  - exclude_reason: short reason or empty string.

Return every listed shape exactly once in `shapes`, using the given shape_id values.
""".strip()


_LEGAL_STRONG = ("deloitte refers to", "dttl", "all rights reserved", "deloitte touche tohmatsu limited",
                 "legally separate and independent")
_LEGAL_NOTICE = ("strictly confidential", "for internal use only")
_LEGAL_WORDS = ("copyright", "\u00a9", "(c) ", "liability", "limited by guarantee", "network of member firms",
                "independent entities", "private company", "please see", "legal structure")


def _is_legal_notice(text_lower: str) -> bool:
    """A legal disclaimer / copyright / confidentiality notice (kept as is). "member firms" also appears in
    ordinary sample text ("...with oversight from our Member Firms"), so it no longer makes a box a notice on
    its own: such body text was kept on generated slides instead of being filled, and the real content was
    missing, squeezed into another box, or the old text ran past the footer."""
    if any(kw in text_lower for kw in _LEGAL_STRONG):
        return True
    if any(kw in text_lower for kw in _LEGAL_NOTICE) and len(text_lower) <= 120:
        return True
    return "member firm" in text_lower and any(w in text_lower for w in _LEGAL_WORDS)


def spec() -> AgentSpec:
    return AgentSpec(key="template-analyst", instructions=INSTRUCTIONS, output_model=SlideAnalysis)


def _shape_payload(shape: ShapeProfile, slide_w: int, slide_h: int) -> dict:
    payload = {
        "shape_id": shape.shape_id,
        "kind": shape.kind,
        "placeholder_type": shape.placeholder_type,
        "in_group": bool(shape.group_path),
        "x_pct": round(100 * shape.bbox.x / slide_w, 1), "y_pct": round(100 * shape.bbox.y / slide_h, 1),
        "w_pct": round(100 * shape.bbox.w / slide_w, 1), "h_pct": round(100 * shape.bbox.h / slide_h, 1),
        "text": shape.text[:400],
    }
    if shape.paragraphs:
        payload["paragraphs"] = [
            {"i": p.index, "lvl": p.level, "bold": p.bold, "pt": p.font_size_pt, "bullet": p.has_bullet,
             "text": p.text[:120]} for p in shape.paragraphs
        ]
    if shape.capacity:
        payload["capacity"] = {"max_chars": shape.capacity.max_chars, "max_lines": shape.capacity.max_lines,
                               "single_line": shape.capacity.single_line}
    if shape.table:
        payload["table"] = {"rows": shape.table.rows, "cols": shape.table.cols}
    if shape.chart:
        payload["chart"] = shape.chart.model_dump()
    return payload


def deck_context(profile: TemplateProfile) -> dict:
    counts: Counter[str] = Counter()
    for slide in profile.slides:
        for text in {s.text.strip() for s in slide.shapes if s.text.strip()}:
            counts[text] += 1
    threshold = max(3, len(profile.slides) // 4)
    repeated = [t[:80] for t, n in counts.most_common(40) if n >= threshold]
    outline = []
    for slide in profile.slides:
        texts = sorted((s for s in slide.shapes if s.text.strip()),
                       key=lambda s: -(s.paragraphs[0].font_size_pt if s.paragraphs else 0))
        outline.append(f"{slide.index}: {texts[0].text.strip()[:70] if texts else '(no text)'}")
    return {"slide_count": len(profile.slides), "outline": outline, "repeated_texts": repeated}


def _prompt(slide: SlideProfile, profile: TemplateProfile, context: dict) -> str:
    shapes = [_shape_payload(s, profile.slide_width_emu, profile.slide_height_emu) for s in slide.shapes]
    return (
        f"Slide {slide.index} of {context['slide_count']} (layout '{slide.layout_name}', hidden={slide.hidden}).\n"
        f"Image 1 = clean render, Image 2 = render with shape IDs.\n\n"
        f"SHAPES:\n{json.dumps(shapes, ensure_ascii=False)}\n\n"
        f"DECK OUTLINE (slide: largest text):\n" + "\n".join(context["outline"]) + "\n\n"
        f"TEXTS REPEATED ON MANY SLIDES:\n{json.dumps(context['repeated_texts'], ensure_ascii=False)}"
    )


def _merge(slide: SlideProfile, passes: list[SlideAnalysis]) -> None:
    """Apply analyst passes to the slide; disagreements are resolved conservatively and flagged."""
    first = passes[0]
    by_pass = [{a.shape_id: a for a in p.shapes} for p in passes]
    disagreements = 0
    for shape in slide.shapes:
        votes = [bp[shape.shape_id] for bp in by_pass if shape.shape_id in bp]
        if not votes:
            shape.cls = "content" if shape.text.strip() or shape.table or shape.chart else "decorative"
            shape.confidence = 0.0
            shape.needs_review = True
            log.warning("Slide %d shape #%d missing from analyst output -> %s (review)", slide.index, shape.shape_id, shape.cls)
            continue
        classes = {v.cls for v in votes}
        shape.role = votes[0].role
        shape.item_index = votes[0].item_index
        shape.confidence = min(v.confidence for v in votes)
        if len(classes) == 1:
            shape.cls = votes[0].cls
        else:
            disagreements += 1
            shape.cls = "content" if "content" in classes else votes[0].cls
            shape.needs_review = True
            log.warning("Slide %d shape #%d analyst disagreement %s -> %s (review)", slide.index, shape.shape_id,
                        sorted(classes), shape.cls)
        if len({v.item_index for v in votes}) > 1:
            shape.needs_review = True
        if shape.confidence < 0.6:
            shape.needs_review = True

        # Deterministic guard: protect legal disclaimers, copyrights, and confidentiality notices
        text_lower = shape.text.lower()
        if _is_legal_notice(text_lower):
            shape.cls = "fixed"
            shape.role = "caption"
            shape.confidence = 1.0
            log.info("Slide %d shape #%d matched legal/confidential disclaimer -> forced cls=fixed", slide.index, shape.shape_id)
        elif is_image_placeholder(shape):
            shape.cls, shape.role, shape.item_index, shape.confidence = "fixed", "picture", None, 1.0
            log.info("Slide %d shape #%d is an image/photo placeholder (%r) -> kept as is", slide.index,
                     shape.shape_id, shape.text[:40])

    if len({p.item_count for p in passes}) > 1:
        disagreements += 1
        log.warning("Slide %d item_count disagreement %s", slide.index, [p.item_count for p in passes])

    slide.analysis = SlideAnalysisInfo(
        purpose=first.purpose, category=first.category, best_for=first.best_for, background=first.background,
        has_title=first.has_title, item_count=first.item_count,
        items_removable=all(p.items_removable for p in passes),
        reading_order=first.reading_order, icon_meanings=first.icon_meanings,
        exclude=any(p.exclude for p in passes) or slide.hidden,
        exclude_reason=next((p.exclude_reason for p in passes if p.exclude), "hidden slide" if slide.hidden else ""),
        analyst_disagreements=disagreements,
    )


def analyze_template(agents: AzureAgents, profile: TemplateProfile) -> TemplateProfile:
    """Runs the analyst concurrently across slides while preserving identical per-slide prompts and pass consensus."""
    context = deck_context(profile)
    agent_spec = spec()
    slides_to_analyze: list[SlideProfile] = []

    for slide in profile.slides:
        if slide.is_synthetic_layout:
            # Classified deterministically in profiler.py (no rendered image exists to send to
            # the vision model for a bare, otherwise-unused layout).
            log.info("Slide %d is a layout-fallback candidate; skipped analyst", slide.index)
            continue
        if not slide.shapes:
            slide.analysis = SlideAnalysisInfo(purpose="No fillable shapes", category="image",
                                               exclude=slide.hidden, exclude_reason="hidden slide" if slide.hidden else "")
            log.info("Slide %d has no fillable shapes; skipped analyst", slide.index)
            continue
        slides_to_analyze.append(slide)

    def _analyze_one(slide: SlideProfile) -> None:
        prompt = _prompt(slide, profile, context)
        images = [Path(p) for p in (slide.render_png, slide.marked_png) if p and Path(p).is_file()]
        passes = [agents.run(agent_spec, prompt, images, label=f"slide {slide.index} pass {n + 1}")
                  for n in range(settings.analyst_passes)]
        _merge(slide, passes)
        log.info("Slide %d -> %s | items=%d | exclude=%s | disagreements=%d", slide.index,
                 slide.analysis.category, slide.analysis.item_count, slide.analysis.exclude,
                 slide.analysis.analyst_disagreements)

    if slides_to_analyze:
        workers = min(6, len(slides_to_analyze))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="analyst") as pool:
            list(pool.map(_analyze_one, slides_to_analyze))
    return profile
