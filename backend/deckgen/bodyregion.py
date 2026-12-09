"""Generated body areas for title-only designs.

Many corporate templates contain designs that are only a title bar (a "Title" / "Title only" layout, or an
unused layout synthesised as a layout fallback). When the planner put a content slide with bullets on such a
design, every item was dropped (there was no shape to hold it) and the generated slide showed nothing but a
title - one of the root causes of blank slides. Instead of rejecting those designs, the free area below the
title is turned into a body text box aligned with the title, styled with the theme's body font, so the design
carries text exactly like a native body placeholder would.
"""

from deckgen import fonts
from deckgen.catalog import usable_slides
from deckgen.log import get_logger
from deckgen.ooxml import EMU_PER_PT
from deckgen.schemas import BBox, Capacity, ParagraphProto, ShapeProfile, SlideProfile, TemplateProfile

log = get_logger(__name__)

GENERATED_SHAPE_ID = 31_999          # cNvPr id of the generated body box (engine checks it is unused)
BODY_PT = 14.0                       # theme body size of the generated area (sub-bullets: SUB_BODY_PT)
SUB_BODY_PT = 12.0
LINE_FACTOR = 1.2
CAPACITY_SAFETY = 0.92
INSET_LR_EMU = 91_440
INSET_TB_EMU = 45_720
MIN_HEIGHT_FRACTION = 0.30           # the free area must be at least 30% of the slide height
BOTTOM_LIMIT_FRACTION = 0.88         # stay clear of footer / page-number band
GAP_FRACTION = 0.03                  # air between title and body

_DATA_ROLES = {"body", "bullets", "heading", "quote", "kpi_value", "table", "chart", "label", "caption"}


def _title_shape(slide: SlideProfile) -> ShapeProfile | None:
    titles = [s for s in slide.shapes if s.cls == "content" and
              (s.role == "title" or s.placeholder_type in ("TITLE", "CENTER_TITLE"))]
    return max(titles, key=lambda s: s.bbox.w * s.bbox.h) if titles else None


def _is_title_only(slide: SlideProfile, title: ShapeProfile) -> bool:
    if slide.analysis.item_count > 0 or slide.analysis.background == "dark":
        return False
    for s in slide.shapes:
        if s is title or s.cls != "content":
            continue
        if s.table or s.chart or s.role in _DATA_ROLES or s.item_index is not None:
            return False
        if s.role not in ("subtitle",):
            return False
    return True


def _decorations(template_path) -> dict[str, list[BBox]]:
    """layout partname -> boxes of the non-placeholder shapes its layout and master draw on every slide
    (separator lines, logos, icons). They are not in the slide profile but are visible on the slide."""
    out: dict[str, list[BBox]] = {}
    if not template_path:
        return out
    try:
        from pptx import Presentation
        prs = Presentation(str(template_path))
    except Exception as exc:                         # decorations are a refinement only
        log.debug("Layout decorations not read (%s)", exc)
        return out
    area = prs.slide_width * prs.slide_height
    for master in prs.slide_masters:
        master_boxes = [BBox(x=s.left, y=s.top, w=s.width, h=s.height) for s in master.shapes
                        if not s.is_placeholder and s.width is not None and s.height is not None]
        for layout in master.slide_layouts:
            boxes = [BBox(x=s.left, y=s.top, w=s.width, h=s.height) for s in layout.shapes
                     if not s.is_placeholder and s.width is not None and s.height is not None]
            out[str(layout.part.partname)] = [b for b in boxes + master_boxes if b.w * b.h < 0.6 * area]
    return out


def _free_area(slide: SlideProfile, title: ShapeProfile, slide_w: int, slide_h: int,
               decorations: list[BBox] | None = None) -> BBox | None:
    left, width = title.bbox.x, title.bbox.w
    if width < 0.45 * slide_w:                     # a narrow title box: use the slide's content width
        left, width = int(0.05 * slide_w), int(0.90 * slide_w)
    lowest = max([title.bbox.y + title.bbox.h] + [s.bbox.y + s.bbox.h for s in slide.shapes
                                                   if s.cls == "content" and s.role == "subtitle"])
    top = int(lowest + GAP_FRACTION * slide_h)
    bottom = int(BOTTOM_LIMIT_FRACTION * slide_h)
    for s in slide.shapes:                          # never overlap anything already on the slide
        if s is title or s.role == "subtitle" and s.cls == "content":
            continue
        b = s.bbox
        if b.x >= left + width or b.x + b.w <= left or b.y + b.h <= top:
            continue
        if b.y <= top:                              # something already sits in the area -> no room
            return None
        bottom = min(bottom, int(b.y - GAP_FRACTION * slide_h / 2))
    # layout/master art (separator lines, icons): near the top of the area -> start below it, else stop above it
    for b in sorted(decorations or [], key=lambda d: d.y):
        if b.x >= left + width or b.x + b.w <= left or b.y + b.h <= top or b.y >= bottom:
            continue
        if b.y < top + 0.35 * (bottom - top):
            top = int(b.y + b.h + GAP_FRACTION * slide_h / 2)
        else:
            bottom = min(bottom, int(b.y - GAP_FRACTION * slide_h / 2))
    if bottom - top < MIN_HEIGHT_FRACTION * slide_h:
        return None
    return BBox(x=left, y=top, w=width, h=bottom - top)


def _paragraphs(font: str) -> list[ParagraphProto]:
    return [
        ParagraphProto(index=0, level=0, text="", bold=False, italic=False, font_size_pt=BODY_PT, font_name=font,
                       has_bullet=True, alignment="l"),
        ParagraphProto(index=1, level=1, text="", bold=False, italic=False, font_size_pt=SUB_BODY_PT,
                       font_name=font, has_bullet=True, alignment="l"),
    ]


def _capacity(box: BBox, font: str) -> Capacity:
    usable_w = (box.w - 2 * INSET_LR_EMU) / EMU_PER_PT - 18.0          # minus bullet indent
    usable_h = (box.h - 2 * INSET_TB_EMU) / EMU_PER_PT
    line_h = BODY_PT * LINE_FACTOR
    try:
        cpl = fonts.chars_per_line(font, BODY_PT, usable_w)
    except Exception:                                                  # font lookup failed -> rough estimate
        cpl = max(1, int(usable_w / (BODY_PT * 0.5)))
    max_lines = max(1, int(usable_h // line_h))
    return Capacity(usable_width_pt=round(usable_w, 1), usable_height_pt=round(usable_h, 1),
                    font_size_pt=BODY_PT, line_height_pt=round(line_h, 2),
                    vertical_insets_pt=round(2 * INSET_TB_EMU / EMU_PER_PT, 2), chars_per_line=cpl,
                    max_lines=max_lines, max_chars=max(1, int(cpl * max_lines * CAPACITY_SAFETY)),
                    original_chars=0, single_line=False, grows_with_text=False)


def add_body_regions(profile: TemplateProfile, template_path=None) -> TemplateProfile:
    font = profile.theme_fonts.get("minor") or "Arial"
    decorations = _decorations(template_path or profile.source_file)
    reserved = {profile.cover_slide_index, profile.closing_slide_index, *profile.section_slide_indices}
    added = []
    for slide in usable_slides(profile):
        slide.shapes = [s for s in slide.shapes if not s.generated]      # idempotent on cached profiles
        if slide.index in reserved or any(s.shape_id == GENERATED_SHAPE_ID for s in slide.shapes):
            continue
        title = _title_shape(slide)
        if title is None or not _is_title_only(slide, title):
            continue
        box = _free_area(slide, title, profile.slide_width_emu, profile.slide_height_emu,
                         decorations.get(slide.layout_part, []))
        if box is None:
            continue
        slide.shapes.append(ShapeProfile(
            shape_id=GENERATED_SHAPE_ID, name="Body (generated)", kind="text", bbox=box,
            text="", paragraphs=_paragraphs(font), wrap=True, autofit="none", capacity=_capacity(box, font),
            cls="content", role="body", item_index=None, confidence=1.0, generated=True))
        if "body" not in slide.analysis.purpose.lower():
            slide.analysis.purpose = (slide.analysis.purpose + " " if slide.analysis.purpose else "") + \
                "Title with a full-width body text area (bullets / paragraphs)."
        slide.analysis.best_for = list(dict.fromkeys(slide.analysis.best_for + ["detailed text", "bullet list"]))
        added.append(slide.index)
    if added:
        log.info("Title-only designs given a body text area (no more title-only blank slides): %s", added)
    return profile
