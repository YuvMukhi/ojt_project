"""Structural template inspection with python-pptx + lxml + Pillow.

Produces the code-derived half of the template profile: every shape, its absolute geometry, paragraph formatting prototypes, inherited fonts, and computed text capacity.
"""

import hashlib
import math
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from deckgen.log import get_logger

from deckgen import fonts
from deckgen.ooxml import (DEFAULT_LR_INSET, DEFAULT_TB_INSET, DIAGRAM_URI, EMU_PER_PT, NS, StyleChain,
                           delete_slide, resolve_typeface, theme_fonts)
from deckgen.schemas import (BBox, Capacity, ChartInfo, MasterTextShape, ParagraphProto, ShapeProfile,
                             SlideAnalysisInfo, SlideProfile, TableInfo, TemplateProfile)

log = get_logger(__name__)

CAPACITY_SAFETY = 0.92
LINE_HEIGHT_FACTOR = 1.2


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Geometry (groups store children in their own child coordinate space)
Transform = tuple[float, float, float, float]  # X = ax*x + bx ; Y = ay*y + by
IDENTITY: Transform = (1.0, 0.0, 1.0, 0.0)


def _group_transform(group, parent: Transform) -> Transform:
    xfrm = group._element.find("p:grpSpPr/a:xfrm", NS)
    off, ext = xfrm.find("a:off", NS), xfrm.find("a:ext", NS)
    ch_off, ch_ext = xfrm.find("a:chOff", NS), xfrm.find("a:chExt", NS)
    sx = int(ext.get("cx")) / max(1, int(ch_ext.get("cx")))
    sy = int(ext.get("cy")) / max(1, int(ch_ext.get("cy")))
    bx = int(off.get("x")) - int(ch_off.get("x")) * sx
    by = int(off.get("y")) - int(ch_off.get("y")) * sy
    pax, pbx, pay, pby = parent
    return (pax * sx, pax * bx + pbx, pay * sy, pay * by + pby)


def _bbox(shape, t: Transform) -> BBox:
    ax, bx, ay, by = t
    return BBox(x=round(ax * (shape.left or 0) + bx), y=round(ay * (shape.top or 0) + by),
                w=round(ax * (shape.width or 0)), h=round(ay * (shape.height or 0)))

# Text formatting
def _ph_type(shape) -> str | None:
    return shape.placeholder_format.type.name if shape.is_placeholder else None


def _bool_attr(value: str | None) -> bool | None:
    return None if value is None else value in {"1", "true"}


def _paragraph_proto(index: int, para, chain: StyleChain, fonts_map: dict[str, str]) -> ParagraphProto:
    p = para._p
    ppr = p.find("a:pPr", NS)
    level = int(ppr.get("lvl", "0")) if ppr is not None else 0
    run_rpr = p.find("a:r/a:rPr", NS)
    end_rpr = p.find("a:endParaRPr", NS)

    size = None
    bold = None
    italic = None
    latin = None
    for rpr in (run_rpr, end_rpr):
        if rpr is None:
            continue
        size = size or rpr.get("sz")
        bold = bold if bold is not None else _bool_attr(rpr.get("b"))
        italic = italic if italic is not None else _bool_attr(rpr.get("i"))
        latin_el = rpr.find("a:latin", NS)
        latin = latin or (latin_el.get("typeface") if latin_el is not None else None)
    size = size or chain.def_rpr_attr(level, "sz") or "1800"
    bold = bold if bold is not None else bool(_bool_attr(chain.def_rpr_attr(level, "b")))
    italic = italic if italic is not None else bool(_bool_attr(chain.def_rpr_attr(level, "i")))
    latin = resolve_typeface(latin or chain.def_latin(level), fonts_map, chain.is_title)

    if ppr is not None and ppr.find("a:buNone", NS) is not None:
        has_bullet = False
    elif ppr is not None and (ppr.find("a:buChar", NS) is not None or ppr.find("a:buAutoNum", NS) is not None):
        has_bullet = True
    else:
        inherited = chain.ppr_child(level, "a:buNone") is None and (
            chain.ppr_child(level, "a:buChar") is not None or chain.ppr_child(level, "a:buAutoNum") is not None)
        has_bullet = inherited

    align = (ppr.get("algn") if ppr is not None else None) or chain.ppr_attr(level, "algn") or "l"
    return ParagraphProto(index=index, level=level, text=para.text, bold=bold, italic=italic,
                          font_size_pt=int(size) / 100, font_name=latin, has_bullet=has_bullet, alignment=align,
                          space_before_pt=_paragraph_space(ppr, chain, level, "a:spcBef", int(size) / 100),
                          space_after_pt=_paragraph_space(ppr, chain, level, "a:spcAft", int(size) / 100))


def _paragraph_space(ppr, chain: StyleChain, level: int, tag: str, size_pt: float) -> float:
    """Space before / after a paragraph in pt (own pPr, else inherited from the shape / layout / master list
    styles). It is drawn by PowerPoint, so text fitting has to count it."""
    spc = ppr.find(tag, NS) if ppr is not None else None
    spc = spc if spc is not None else chain.ppr_child(level, tag)
    if spc is None:
        return 0.0
    pts, pct = spc.find("a:spcPts", NS), spc.find("a:spcPct", NS)
    try:
        if pts is not None:
            return int(pts.get("val")) / 100
        if pct is not None:
            return size_pt * LINE_HEIGHT_FACTOR * int(pct.get("val")) / 100000
    except (TypeError, ValueError):
        pass
    return 0.0


def _line_spacing(para, chain: StyleChain, level: int, size_pt: float) -> float:
    ppr = para._p.find("a:pPr", NS)
    ln = ppr.find("a:lnSpc", NS) if ppr is not None else None
    ln = ln if ln is not None else chain.ppr_child(level, "a:lnSpc")
    if ln is not None and ln.find("a:spcPts", NS) is not None:
        return int(ln.find("a:spcPts", NS).get("val")) / 100
    pct = int(ln.find("a:spcPct", NS).get("val")) / 100000 if ln is not None and ln.find("a:spcPct", NS) is not None else 1.0
    return size_pt * LINE_HEIGHT_FACTOR * pct


def _margin_left_pt(para, chain: StyleChain, level: int) -> float:
    ppr = para._p.find("a:pPr", NS)
    mar = (ppr.get("marL") if ppr is not None else None) or chain.ppr_attr(level, "marL") or "0"
    return int(mar) / EMU_PER_PT


def _capacity(shape, bbox: BBox, rotation: float, paragraphs: list[ParagraphProto], chain: StyleChain,
              slide_h: int) -> tuple[Capacity, bool, str]:
    wrap = (chain.body_attr("wrap") or "square") != "none"
    autofit, font_scale = chain.autofit()
    l_ins = int(chain.body_attr("lIns") or DEFAULT_LR_INSET)
    r_ins = int(chain.body_attr("rIns") or DEFAULT_LR_INSET)
    t_ins = int(chain.body_attr("tIns") or DEFAULT_TB_INSET)
    b_ins = int(chain.body_attr("bIns") or DEFAULT_TB_INSET)

    w, h = (bbox.h, bbox.w) if round(rotation) % 180 == 90 else (bbox.w, bbox.h)

    # The dominant paragraph (most text) decides the measurement font.
    dominant = max(paragraphs, key=lambda p: len(p.text)) if paragraphs else None
    size = (dominant.font_size_pt if dominant else 18.0) * font_scale
    family = dominant.font_name if dominant else "Arial"
    bold = dominant.bold if dominant else False
    para_obj = shape.text_frame.paragraphs[dominant.index] if dominant else shape.text_frame.paragraphs[0]
    level = dominant.level if dominant else 0

    usable_w = max(1.0, (w - l_ins - r_ins) / EMU_PER_PT - _margin_left_pt(para_obj, chain, level))
    usable_h = max(1.0, (h - t_ins - b_ins) / EMU_PER_PT)
    line_h = _line_spacing(para_obj, chain, level, size)
    cpl = fonts.chars_per_line(family, size, usable_w, bold)
    max_lines = 1 if not wrap else max(1, math.floor(usable_h / line_h))
    original = sum(len(p.text) for p in paragraphs)
    cap = Capacity(
        usable_width_pt=round(usable_w, 1), usable_height_pt=round(usable_h, 1), font_size_pt=round(size, 1),
        line_height_pt=round(line_h, 2), vertical_insets_pt=round((t_ins + b_ins) / EMU_PER_PT, 2), chars_per_line=cpl, max_lines=max_lines,
        max_chars=max(1, math.floor(cpl * max_lines * CAPACITY_SAFETY)), original_chars=original,
        single_line=not wrap or max_lines == 1, grows_with_text=autofit == "shape",
    )
    return cap, wrap, autofit

# Shapes
def _image_coverage_pct(shapes: list[ShapeProfile], slide_w: int, slide_h: int) -> float:
    """Fraction of the slide area covered by picture-kind shapes (clipped to slide bounds, summed,
    capped at 1.0 -- a deliberately simple approximation, not an occlusion-aware union)."""
    slide_area = slide_w * slide_h
    if slide_area <= 0:
        return 0.0
    covered = 0
    for shape in shapes:
        if shape.kind != "picture":
            continue
        b = shape.bbox
        x0, y0 = max(0, b.x), max(0, b.y)
        x1, y1 = min(slide_w, b.x + b.w), min(slide_h, b.y + b.h)
        if x1 > x0 and y1 > y0:
            covered += (x1 - x0) * (y1 - y0)
    return min(1.0, covered / slide_area)


def _kind(shape) -> str:
    if getattr(shape, "has_chart", False) and shape.has_chart:
        return "chart"
    if getattr(shape, "has_table", False) and shape.has_table:
        return "table"
    if shape._element.tag.endswith("}graphicFrame") and DIAGRAM_URI in shape._element.xml:
        return "smartart"
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE or shape._element.tag.endswith("}pic"):
        return "picture"
    if shape.is_placeholder:
        return "placeholder"
    if shape.has_text_frame and shape.text_frame.text.strip():
        return "text"
    return "graphic"


def _profile_shape(shape, t: Transform, group_path: list[int], prs, fonts_map, slide_h,
                   graphics: list[BBox]) -> ShapeProfile | None:
    kind = _kind(shape)
    bbox = _bbox(shape, t)
    if kind == "graphic":
        graphics.append(bbox)
        return None
    rotation = float(getattr(shape, "rotation", 0.0) or 0.0)
    ph_type = _ph_type(shape)
    profile = ShapeProfile(
        shape_id=shape.shape_id, name=shape.name, kind=kind, placeholder_type=ph_type,
        placeholder_idx=shape.placeholder_format.idx if shape.is_placeholder else None,
        bbox=bbox, rotation=rotation, group_path=group_path,
    )
    if shape.has_text_frame and kind in {"text", "placeholder"}:
        chain = StyleChain(shape, prs, ph_type)
        paragraphs = [_paragraph_proto(i, p, chain, fonts_map) for i, p in enumerate(shape.text_frame.paragraphs)]
        capacity, wrap, autofit = _capacity(shape, bbox, rotation, paragraphs, chain, slide_h)
        profile.text = shape.text_frame.text
        profile.paragraphs = paragraphs
        profile.capacity = capacity
        profile.wrap = wrap
        profile.autofit = autofit
    if kind == "table":
        table = shape.table
        cells = [[cell.text for cell in row.cells] for row in table.rows]
        profile.table = TableInfo(rows=len(table.rows), cols=len(table.columns), cells=cells)
        profile.text = "\n".join(" | ".join(r) for r in cells)
    if kind == "chart":
        chart = shape.chart
        plot = chart.plots[0]
        profile.chart = ChartInfo(chart_type=str(chart.chart_type), categories=[str(c) for c in plot.categories],
                                  series_names=[s.name for s in plot.series])
    return profile


def _walk(shapes, t: Transform, group_path: list[int], prs, fonts_map, slide_h, out: list[ShapeProfile],
          graphics: list[BBox]) -> None:
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            _walk(shape.shapes, _group_transform(shape, t), group_path + [shape.shape_id], prs, fonts_map, slide_h,
                  out, graphics)
            continue
        profile = _profile_shape(shape, t, group_path, prs, fonts_map, slide_h, graphics)
        if profile is not None:
            out.append(profile)


def _adjust_growing_capacity(shapes: list[ShapeProfile], graphics: list[BBox], slide_h: int) -> None:
    """Shapes with 'resize shape to fit text' grow downwards until they hit the next shape below them,
    the bottom of a graphic that contains them (a card, a box), or the bottom margin.
    Their capacity is the room down to that limit, not their current height."""
    for shape in shapes:
        cap = shape.capacity
        if cap is None or not cap.grows_with_text or not shape.wrap:
            continue
        b = shape.bbox
        limit = slide_h - int(slide_h * 0.07)
        for other in shapes:
            o = other.bbox
            if other is shape or o.y < b.y + b.h * 0.5:
                continue
            if o.x < b.x + b.w and o.x + o.w > b.x:
                limit = min(limit, o.y)
        for g in graphics:
            contains = g.x <= b.x + 1 and g.x + g.w >= b.x + b.w - 1 and g.y <= b.y + 1 and g.y + g.h >= b.y + b.h - 1
            if contains:
                limit = min(limit, g.y + g.h)
            elif g.y >= b.y + b.h * 0.5 and g.x < b.x + b.w and g.x + g.w > b.x and g.w * g.h > 0:
                limit = min(limit, g.y)
        room = max(b.h, limit - b.y - 45720)
        usable_h = max(1.0, room / EMU_PER_PT - cap.vertical_insets_pt)
        cap.usable_height_pt = round(usable_h, 1)
        cap.max_lines = max(1, math.floor(usable_h / cap.line_height_pt))
        cap.max_chars = max(1, math.floor(cap.chars_per_line * cap.max_lines * CAPACITY_SAFETY))
        cap.single_line = cap.max_lines == 1


# ======================================================================
# Bounded layout fallback: synthesize a slide profile from a bare, otherwise-unused slideLayout
# (used when no existing template slide fits the content -- see catalog.py / planner.py).
# Classification here is purely deterministic (placeholder_type), not vision-based: there is no
# rendered image of a bare layout to send to the Template Analyst agent.
# ======================================================================

_LAYOUT_TITLE_TYPES = {"TITLE", "CENTER_TITLE", "VERTICAL_TITLE"}
_LAYOUT_SUBTITLE_TYPES = {"SUBTITLE"}
_LAYOUT_BODY_TYPES = {"BODY", "OBJECT", "VERTICAL_BODY", "VERTICAL_OBJECT"}


def _classify_layout_shape(shape: ShapeProfile) -> None:
    """Deterministically classify a shape profiled from a freshly-cloned, still-empty layout
    placeholder. Scoped to text-only placeholders (title/subtitle/body): a cloned chart/table/
    picture placeholder is structurally just an empty shape, and this pipeline has no machinery
    to turn it into a real chart/table/image, so it is left cls="fixed" (never auto-filled)."""
    if shape.placeholder_type in _LAYOUT_TITLE_TYPES:
        shape.cls, shape.role = "content", "title"
    elif shape.placeholder_type in _LAYOUT_SUBTITLE_TYPES:
        shape.cls, shape.role = "content", "subtitle"
    elif shape.placeholder_type in _LAYOUT_BODY_TYPES:
        shape.cls, shape.role = "content", "body"
    else:
        shape.cls, shape.role = "fixed", "other"
    shape.item_index = None
    shape.confidence = 1.0
    shape.needs_review = False


def _inspect_unused_layouts(prs, fonts_map: dict[str, str], slide_h: int,
                            used_layout_parts: set[str]) -> list[SlideProfile]:
    """For every slideLayout not already backing a real (usable or excluded) slide, profile a
    throwaway slide created from it (prs.slides.add_slide(layout)), then remove that throwaway
    slide again so the inspected Presentation is left exactly as it was found.

    Shape ids assigned by add_slide() are deterministic given the same layout (a simple counter
    over the layout's own cloneable placeholders), so engine.py's later clone_from_layout() call
    at build time reproduces the exact same ids this profiling pass records."""
    synthetic: list[SlideProfile] = []
    next_index = -1
    for master in prs.slide_masters:
        for layout in master.slide_layouts:
            layout_part = str(layout.part.partname)
            if layout_part in used_layout_parts:
                continue
            temp_slide = prs.slides.add_slide(layout)
            try:
                shapes: list[ShapeProfile] = []
                graphics: list[BBox] = []
                _walk(temp_slide.shapes, IDENTITY, [], prs, fonts_map, slide_h, shapes, graphics)
                _adjust_growing_capacity(shapes, graphics, slide_h)
                for shape in shapes:
                    _classify_layout_shape(shape)
                has_title = any(s.role == "title" for s in shapes)
                analysis = SlideAnalysisInfo(
                    purpose=f"Blank layout design ('{layout.name}') used only when no existing "
                            f"slide design fits the content.",
                    category="layout-fallback", best_for=[], background="light", has_title=has_title,
                    item_count=0, items_removable=False, reading_order="", icon_meanings=[],
                    exclude=False, exclude_reason="", analyst_disagreements=0,
                )
                synthetic.append(SlideProfile(
                    index=next_index, slide_id=temp_slide.slide_id, layout_name=layout.name,
                    layout_part=layout_part, hidden=False, shapes=shapes, analysis=analysis,
                    is_synthetic_layout=True,
                ))
                next_index -= 1
            finally:
                delete_slide(prs, temp_slide)
    log.info("Layout fallback: %d otherwise-unused slideLayout(s) profiled as synthetic candidates",
             len(synthetic))
    return synthetic


def _master_text_shapes(prs) -> list[MasterTextShape]:
    found: list[MasterTextShape] = []
    for master in prs.slide_masters:
        for owner in [master, *master.slide_layouts]:
            for shape in owner.shapes:
                # Layout/master placeholders only hold prompt text, except footer-type fields that render on slides.
                if shape.is_placeholder and shape.placeholder_format.type.name not in {"FOOTER", "DATE"}:
                    continue
                if shape.has_text_frame and shape.text_frame.text.strip():
                    found.append(MasterTextShape(part=str(owner.part.partname), shape_id=shape.shape_id,
                                                 text=shape.text_frame.text.strip()))
    return found


def inspect_template(pptx_path: Path) -> TemplateProfile:
    log.info("Inspecting template structure: %s", pptx_path)
    prs = Presentation(str(pptx_path))
    fonts_map = theme_fonts(prs)
    slide_w = prs.slide_width
    slide_h = prs.slide_height
    slides: list[SlideProfile] = []
    for index, slide in enumerate(prs.slides, start=1):
        shapes: list[ShapeProfile] = []
        graphics: list[BBox] = []
        _walk(slide.shapes, IDENTITY, [], prs, fonts_map, slide_h, shapes, graphics)
        _adjust_growing_capacity(shapes, graphics, slide_h)
        hidden = slide._element.get("show") == "0"
        layout_part = str(slide.slide_layout.part.partname)
        image_pct = _image_coverage_pct(shapes, slide_w, slide_h)
        slides.append(SlideProfile(index=index, slide_id=slide.slide_id, layout_name=slide.slide_layout.name,
                                   layout_part=layout_part, hidden=hidden, shapes=shapes,
                                   image_coverage_pct=image_pct))
        log.debug("Slide %d: layout='%s' shapes=%d hidden=%s image_coverage=%.2f", index, slide.slide_layout.name,
                 len(shapes), hidden, image_pct)

    # Bounded layout fallback: profile any slideLayout not already backing one of the real slides
    # above, so the planner can synthesize a fresh slide from it when nothing else fits.
    used_layout_parts = {s.layout_part for s in slides}
    slides.extend(_inspect_unused_layouts(prs, fonts_map, slide_h, used_layout_parts))

    profile = TemplateProfile(
        source_file=str(pptx_path), sha256=sha256_of(pptx_path),
        slide_width_emu=prs.slide_width, slide_height_emu=prs.slide_height,
        theme_fonts=fonts_map, master_text_shapes=_master_text_shapes(prs), slides=slides,
    )
    log.info("Structural profile: %d slides, %d shapes, %d master/layout text shapes",
             len(slides), sum(len(s.shapes) for s in slides), len(profile.master_text_shapes))
    return profile
