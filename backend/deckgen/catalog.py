"""Views of the template profile for the agents: a compact catalog and a full per-slide fill spec."""

import re
from collections import defaultdict

from deckgen.log import get_logger
from deckgen.schemas import ShapeProfile, SlideProfile, TemplateProfile

log = get_logger(__name__)

FILLABLE = {"content"}

_TITLE_TYPES = {"TITLE", "CENTER_TITLE"}
_SUBTITLE_TYPES = {"SUBTITLE"}

SECTION_SEPARATOR_IMAGE_THRESHOLD = 0.45
SECTION_SEPARATOR_MAX_ITEMS = 1


def is_title_or_subtitle(shape: ShapeProfile) -> bool:
    """True for the deterministic title/subtitle placeholder of a slide (used to enforce the
    title-slide exact-copy rule: only these shapes may ever be filled on the cover slide)."""
    return (shape.placeholder_type in _TITLE_TYPES or shape.role == "title"
            or shape.placeholder_type in _SUBTITLE_TYPES or shape.role == "subtitle")


def is_cover_editable(shape: ShapeProfile) -> bool:
    """Shapes that may change on a genuine cover: title, subtitle and the date field ("Month Year").
    Everything else on the cover (logo, "Private and confidential", art) stays byte-identical."""
    return is_title_or_subtitle(shape) or shape.role == "date"


def is_section_separator(slide: SlideProfile) -> bool:
    """Image-heavy, low-content design (big background art, at most a short title) -- reserved for
    section-divider slides so the art is preserved instead of overloaded with content. Combines the
    code-derived image_coverage_pct (profiler.py) with the template analyst's item_count/table/chart
    signals, so it is only meaningful once analysis has run."""
    if slide.is_synthetic_layout or slide.image_coverage_pct < SECTION_SEPARATOR_IMAGE_THRESHOLD:
        return False
    if slide.analysis.item_count > SECTION_SEPARATOR_MAX_ITEMS:
        return False
    return not any((s.table or s.chart) for s in slide.shapes if s.cls in FILLABLE)


def usable_slides(profile: TemplateProfile) -> list[SlideProfile]:
    """Designs that generated content may be placed on. The template's last slide is never one of them:
    it is appended unchanged as the deck's final slide (cover.resolve_closing)."""
    return [s for s in profile.slides if not s.analysis.exclude and s.index != profile.closing_slide_index]


# ----------------------------------------------------------------------
# Image / photo placeholders
# ----------------------------------------------------------------------
# Templates mark where a photo goes with a short instruction drawn in a shape ("Photo", "Replace with image",
# "Client specific image to be used", "Insert logo here", "[Headshot]" ...). The wording varies, so the text is
# recognised by its vocabulary instead of exact strings: it must name a visual (photo, image, picture, logo,
# headshot, ...) and contain nothing but placeholder/instruction words around it. Real content that merely
# mentions an image ("Image recognition improved claims triage by 30%") has other words and is not matched.
_VISUAL_WORDS = {
    "photo", "photos", "photograph", "photography", "image", "images", "img", "picture", "pictures", "pic",
    "logo", "logos", "headshot", "headshots", "portrait", "illustration", "visual", "visuals", "graphic",
    "graphics", "icon", "icons", "screenshot", "artwork", "imagery", "thumbnail", "avatar", "banner",
}
_PLACEHOLDER_WORDS = {
    "replace", "replaced", "with", "insert", "inserted", "add", "added", "place", "placed", "put", "drop", "paste",
    "here", "your", "our", "client", "clients", "customer", "company", "specific", "relevant", "appropriate",
    "suitable", "to", "be", "is", "used", "use", "goes", "go", "the", "a", "an", "of", "for", "this", "that",
    "placeholder", "holder", "click", "tap", "icon", "or", "and", "team", "member", "person", "profile",
    "project", "case", "study", "brand", "branded", "high", "resolution", "hi", "res", "e", "g", "eg", "etc",
    "optional", "sample", "example", "dummy", "tbd", "tbc", "background", "hero", "cover",
}
_PICTURE_PH = {"PICTURE", "CLIP_ART", "MEDIA_CLIP", "BITMAP"}


def is_image_placeholder_text(text: str) -> bool:
    words = re.findall(r"[a-z]+", (text or "").lower())
    if not words or len(words) > 10:
        return False
    return any(w in _VISUAL_WORDS for w in words) and all(w in _VISUAL_WORDS or w in _PLACEHOLDER_WORDS
                                                        for w in words)


def is_image_placeholder(shape: ShapeProfile) -> bool:
    """A shape whose only job is to mark where an image/photo goes (picture placeholder, or a text shape
    whose text is an image instruction). It must keep its template text and never receive content."""
    if shape.placeholder_type in _PICTURE_PH:
        return True
    if shape.table is not None or shape.chart is not None or not shape.paragraphs:
        return False
    return is_image_placeholder_text(shape.text)


def protect_image_placeholders(profile: TemplateProfile) -> TemplateProfile:
    """Pin image/photo placeholders to cls=fixed so no stage (mapper, cleaner, cover/section fill) touches
    them. Runs on every run, so cached profiles made before this rule get it too."""
    pinned = []
    for slide in profile.slides:
        for shape in slide.shapes:
            if is_image_placeholder(shape) and (shape.cls != "fixed" or shape.role != "picture"):
                shape.cls, shape.role, shape.item_index = "fixed", "picture", None
                pinned.append((slide.index, shape.shape_id, shape.text[:40]))
    if pinned:
        log.info("Image/photo placeholders kept as in the template: %s", pinned)
    return profile


def _slot_text(shape: ShapeProfile) -> str:
    if shape.table:
        return f"table {shape.table.rows}x{shape.table.cols}"
    if shape.chart:
        return f"chart {shape.chart.chart_type} ({len(shape.chart.series_names)} series)"
    if shape.capacity:
        lines = "1 line" if shape.capacity.single_line else f"{shape.capacity.max_lines} lines"
        return f"{shape.role}<= {shape.capacity.max_chars}ch/{lines}"
    return f"{shape.role}"


def slide_card(slide: SlideProfile) -> dict:
    """Compact description of one template slide for the content agent and the deck planner."""
    a = slide.analysis
    standalone: list[str] = []
    per_item: dict[int, list[str]] = defaultdict(list)
    for shape in slide.shapes:
        if shape.cls not in FILLABLE:
            continue
        if shape.item_index is None:
            standalone.append(_slot_text(shape))
        else:
            per_item[shape.item_index].append(_slot_text(shape))
    item_schema = per_item[min(per_item)] if per_item else []
    return {
        "template_slide_index": slide.index,
        "source": "layout_fallback" if slide.is_synthetic_layout else
                  "constant_slide" if slide.source_file else "template_slide",
        "category": a.category,
        "purpose": a.purpose,
        "best_for": a.best_for,
        "background": a.background,
        "has_title": a.has_title,
        "item_count": a.item_count,
        "items_removable": a.items_removable,
        "slots": standalone,
        "each_item": item_schema,
        "icons": a.icon_meanings,
        "has_table": any(s.table for s in slide.shapes if s.cls in FILLABLE),
        "has_chart": any(s.chart for s in slide.shapes if s.cls in FILLABLE),
        "section_separator": is_section_separator(slide),
        "generated_body_area": any(s.generated for s in slide.shapes),
    }


def catalog(profile: TemplateProfile) -> list[dict]:
    cards = [slide_card(s) for s in usable_slides(profile)]
    for card in cards:
        card["cover_design"] = card["template_slide_index"] == profile.cover_slide_index
        card["section_divider_design"] = card["template_slide_index"] in profile.section_slide_indices
    return cards


def fill_spec(slide: SlideProfile) -> dict:
    """Full detail of one slide for the slot mapper: every content shape with formatting prototypes and capacity."""
    shapes = []
    for shape in slide.shapes:
        entry = {
            "shape_id": shape.shape_id,
            "cls": shape.cls,
            "role": shape.role,
            "item_index": shape.item_index,
            "current_text": shape.text[:300],
        }
        if shape.cls in FILLABLE:
            if shape.paragraphs:
                entry["paragraph_styles"] = [
                    {"style_ref": p.index, "level": p.level, "bold": p.bold, "font_pt": p.font_size_pt,
                     "bullet": p.has_bullet} for p in shape.paragraphs
                ]
            if shape.capacity:
                entry["capacity"] = {
                    "max_chars_total": shape.capacity.max_chars, "max_lines": shape.capacity.max_lines,
                    "chars_per_line": shape.capacity.chars_per_line, "single_line": shape.capacity.single_line,
                    "chars_in_template": shape.capacity.original_chars,
                }
            if shape.table:
                entry["table"] = {"rows": shape.table.rows, "cols": shape.table.cols,
                                  "header_row": shape.table.cells[0] if shape.table.cells else []}
            if shape.chart:
                entry["chart"] = shape.chart.model_dump()
        shapes.append(entry)
    return {
        "template_slide_index": slide.index,
        "purpose": slide.analysis.purpose,
        "category": slide.analysis.category,
        "item_count": slide.analysis.item_count,
        "items_removable": slide.analysis.items_removable,
        "reading_order": slide.analysis.reading_order,
        "icon_meanings": slide.analysis.icon_meanings,
        "section_separator": is_section_separator(slide),
        "shapes": shapes,
    }
