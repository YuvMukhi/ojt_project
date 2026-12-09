"""Constant template designs (extra content layouts from a second .pptx).

Why: a user template with only a few content designs forces the planner to repeat the same two or three looks
across a long deck. The constant template (constants/*.pptx, profiled once by constant_template.py into
deckgen/constant/constant_template.json with the same profiling as the user template) adds more content
designs to choose from.

merge_constant_designs() runs on every pipeline run, after the user template is profiled, and turns each usable
constant slide into an ordinary design of the profile:
  * it is offered to the content writer, the deck planner and the variety pass exactly like a template slide
    (same catalog card, same fit / suitability / safety rules - nothing in the planner treats it differently);
  * it is placed on a layout of the USER template (engine.clone_slide + bind_external_geometry);
  * its typography is retyped to the USER template's: every text paragraph takes the font face and size that
    the user template uses for the same role (title, heading, body, label, ...), and its capacity is
    re-measured at that size, so slot budgets are honest and the built slide matches the rest of the deck
    (engine.retype_constant_slide writes the same values into the slide XML);
  * its footer / date / slide-number placeholders are replaced by the user template's own (no "Sample Footer
    Text" from the constant deck).
Designs are matched to the constant .pptx by slide id and checked shape by shape, so a constant deck edited after
profiling never gets a plan for another slide; changed or new slides are reported (re-run constant_template.py).
A missing / unreadable constant template only logs a warning: the deck is then built from the user template alone.
"""

import math
import os
import re
from collections import Counter
from pathlib import Path, PureWindowsPath

from pptx import Presentation

from deckgen import fonts
from deckgen.catalog import is_image_placeholder, is_section_separator, protect_image_placeholders, usable_slides
from deckgen.log import get_logger
from deckgen.profiler import CAPACITY_SAFETY, sha256_of
from deckgen.schemas import ShapeProfile, SlideProfile, TemplateProfile
from deckgen.textfit import _body_pt as textfit_body_pt

log = get_logger(__name__)

SKILL_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = SKILL_DIR
DEFAULT_JSON = SKILL_DIR / "deckgen" / "constant" / "constant_template.json"
SEARCH_DIRS = (REPO_DIR / "constants", SKILL_DIR / "constant", SKILL_DIR / "deckgen" / "constant")
INDEX_BLOCK = 1000           # constant slide k gets index base + k, base = next multiple of 1000 above the template
# cover / closing / divider / contents pages of the constant deck are not content designs (the user template
# provides those)
_NOT_CONTENT = re.compile(r"\bcover\b|title (slide|page)|closing|thank|end slide|disclaimer|section|divider|chapter|"
                          r"agenda|contents|table of content|\bindex\b", re.IGNORECASE)
_MASTER_FIELD_PH = {"FOOTER", "DATE", "SLIDE_NUMBER"}
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"

# Typography roles: a constant shape takes the size / face the user template uses for the same role.
_BODY_ROLES = {"body", "bullets", "quote"}
_ROLE_FALLBACK = {                               # role -> roles of the user template to borrow from, in order
    "title": ["title"],
    "subtitle": ["subtitle", "heading", "title"],
    "heading": ["heading", "subtitle", "label"],
    "label": ["label", "heading", "caption"],
    "caption": ["caption", "label", "body"],
    "number": ["number", "kpi_value", "heading"],
    "kpi_value": ["kpi_value", "number", "heading"],
    "body": ["body"],
    "other": ["body"],
}


def _enabled() -> bool:
    return (os.environ.get("CONSTANT_TEMPLATE_ENABLED") or "true").strip().lower() in {"1", "true", "yes", "y"}


def _json_path() -> Path:
    return Path(os.environ.get("CONSTANT_TEMPLATE_JSON") or DEFAULT_JSON)


# ----------------------------------------------------------------------
# Finding the constant .pptx
# ----------------------------------------------------------------------

def _file_name(recorded: str) -> str:
    """File name of a recorded path, also when it was recorded on Windows and is read on Linux (or back)."""
    return PureWindowsPath(recorded).name if "\\" in recorded else Path(recorded).name


def _pptx_path(constant: TemplateProfile, json_path: Path) -> Path | None:
    """The constant .pptx the JSON was profiled from: CONSTANT_TEMPLATE_PPTX, else the recorded path, else a file
    of the same name in constants/ (repo root), the skill's constant/ or the JSON's own folder, else the only
    .pptx there. A path recorded on another machine (e.g. C:\\Users\\...) is found again by its file name."""
    override = os.environ.get("CONSTANT_TEMPLATE_PPTX")
    if override:
        return Path(override) if Path(override).is_file() else None
    recorded = constant.source_file or ""
    candidates: list[Path] = [Path(recorded)] if recorded else []
    name = _file_name(recorded) if recorded else ""
    dirs = [d for d in (*SEARCH_DIRS, json_path.parent) if d.is_dir()]
    if name:
        candidates += [d / name for d in dirs]
    found = sorted({f.resolve() for d in dirs for f in d.glob("*.pptx") if not f.name.startswith("~$")})
    if len(found) == 1:
        candidates.append(found[0])
    return next((path for path in candidates if path.is_file()), None)


def _slides_by_id(source_prs, constant: TemplateProfile, pptx: Path) -> dict[int, int]:
    """slide_id -> 1-based position in the constant .pptx. Designs are matched by slide id, not by position, so
    deleting, adding or reordering slides in the constant deck after it was profiled never puts one design's
    plan onto another slide. Slides added since then are reported: they are only used after re-profiling."""
    positions = {slide.slide_id: i for i, slide in enumerate(source_prs.slides, start=1)}
    if constant.sha256 and sha256_of(pptx) != constant.sha256:
        profiled = {s.slide_id for s in constant.slides if not s.is_synthetic_layout}
        new = [i for sid, i in positions.items() if sid not in profiled]
        log.warning("Constant template %s changed after it was profiled: designs are matched by slide id and checked "
                    "shape by shape%s. Re-run constant_template.py to profile it again.", pptx.name,
                    f"; its slide(s) {new} are new and NOT used yet" if new else "")
    return positions


def _matches_slide(design: SlideProfile, slide) -> bool:
    """Every box the plan may fill still exists on the constant slide, in the form the engine fills it."""
    by_id = {}
    for el in slide._element.iter():
        if el.tag.endswith("}cNvPr") and str(el.get("id", "")).isdigit():
            by_id[int(el.get("id"))] = (el.get("name", ""), el.getparent().getparent())
    for shape in design.shapes:
        if shape.cls not in ("content", "ordinal") or shape.generated:
            continue
        name, element = by_id.get(shape.shape_id, (None, None))
        if element is None or name != shape.name:
            return False
        if shape.table is not None and next(element.iter(f"{{{_A_NS}}}tbl"), None) is None:
            return False
        if shape.paragraphs and shape.table is None and element.find(f"{{{_P_NS}}}txBody") is None:
            return False
    return True


# ----------------------------------------------------------------------
# Layout binding
# ----------------------------------------------------------------------

def _layouts(prs) -> list:
    return [layout for master in prs.slide_masters for layout in master.slide_layouts]


def _has_title(layout) -> bool:
    return any(ph.placeholder_format.type is not None and ph.placeholder_format.type.name in ("TITLE", "CENTER_TITLE")
               for ph in layout.placeholders)


def _art(layout) -> int:
    return sum(1 for sh in layout.shapes if not sh.is_placeholder)


def _heavy_art(layout, slide_area: int) -> bool:
    """A layout that paints a picture background or a near full-slide picture (title / divider pages): text of a
    light content design placed on it would sit on a photo."""
    bg = layout._element.find("p:cSld/p:bg", {"p": _P_NS})
    if bg is not None and next(bg.iter(f"{{{_A_NS}}}blipFill"), None) is not None:
        return True
    return any(sh.shape_type == 13 and sh.width and sh.height and sh.width * sh.height > 0.5 * slide_area
               for sh in layout.shapes)


def _target_layouts(target_prs, profile: TemplateProfile) -> list:
    """User-template layouts a content slide may sit on: never the cover's or the closing slide's layout
    (title / end slides usually carry full-page art)."""
    reserved = {s.layout_part for s in profile.slides
                if s.index in (profile.cover_slide_index, profile.closing_slide_index)}
    layouts = [lay for lay in _layouts(target_prs) if str(lay.part.partname) not in reserved]
    return layouts or _layouts(target_prs)


def _bind_layout(name: str, wants_title: bool, background: str, layouts: list, content_usage: dict[str, int],
                 usage: dict[str, int], slide_area: int):
    """Layout of the user template for a constant slide whose own layout is `name`: the same name first, then the
    layout the user template's own content pages with the same background (light / dark) use most - so the
    constant design gets the same background, decoration and title style as those pages - then a titled layout,
    then the one with the least art of its own (never a photo background for a light design)."""
    override = (os.environ.get("CONSTANT_TARGET_LAYOUT") or "").strip()
    if override:
        hit = next((lay for lay in layouts if lay.name == override), None)
        if hit is not None:
            return hit
        log.warning("CONSTANT_TARGET_LAYOUT '%s' not found in the template -> automatic choice", override)
    dark = (background or "light").strip().lower() == "dark"

    def key(lay):
        part = str(lay.part.partname)
        return (lay.name.strip().lower() != name.strip().lower(),
                -content_usage.get(part, 0),
                wants_title and not _has_title(lay),
                (not dark) and _heavy_art(lay, slide_area),
                _art(lay),
                -usage.get(part, 0))
    return min(layouts, key=key)


# ----------------------------------------------------------------------
# Which constant slides are content designs
# ----------------------------------------------------------------------

def _carries_content(slide: SlideProfile) -> bool:
    """The design has somewhere to put a content slide's body: a table, a chart, or a multi-line content text
    box besides the title. A design whose only 'content' is SmartArt or a title cannot be filled by the engine
    (it would keep the constant deck's sample text), so it is not offered at all."""
    for s in slide.shapes:
        if s.cls != "content" or is_image_placeholder(s):
            continue
        if s.table is not None or s.chart is not None:
            return True
        if s.kind == "smartart":
            continue
        if s.paragraphs and s.role != "title" and s.placeholder_type not in ("TITLE", "CENTER_TITLE") \
                and s.capacity is not None and not s.capacity.single_line and s.capacity.max_chars >= 80:
            return True
    return False


def _has_smartart_content(slide: SlideProfile) -> bool:
    return any(s.cls == "content" and s.kind == "smartart" for s in slide.shapes)


# ----------------------------------------------------------------------
# Typography of the user template
# ----------------------------------------------------------------------

def _role(shape: ShapeProfile) -> str:
    if shape.placeholder_type in ("TITLE", "CENTER_TITLE") or shape.role == "title":
        return "title"
    if shape.placeholder_type == "SUBTITLE" and shape.role in (None, "subtitle"):
        return "subtitle"
    if shape.role in _BODY_ROLES:
        return "body"
    return shape.role if shape.role in _ROLE_FALLBACK else "other"


def _dominant(shape: ShapeProfile):
    return max(shape.paragraphs, key=lambda p: len(p.text)) if shape.paragraphs else None


def _type_stats(slides: list[SlideProfile]) -> tuple[dict[str, float], dict[str, str]]:
    """Per role: the font size and the font face the slides use most (weighted by the amount of text)."""
    sizes: dict[str, Counter] = {}
    faces: dict[str, Counter] = {}
    for slide in slides:
        for shape in slide.shapes:
            if shape.cls not in ("content", "ordinal") or shape.generated or not shape.paragraphs \
                    or is_image_placeholder(shape):
                continue
            role, dom = _role(shape), _dominant(shape)
            # body text: by amount of text; titles / headings / labels: one vote per box (a long sample
            # sentence must not outvote the other slides)
            weight = max(1, len(shape.text.strip())) if role == "body" else 1
            sizes.setdefault(role, Counter())[dom.font_size_pt] += weight
            faces.setdefault(role, Counter())[dom.font_name] += weight
    return ({r: c.most_common(1)[0][0] for r, c in sizes.items()},
            {r: c.most_common(1)[0][0] for r, c in faces.items()})


def _content_designs(profile: TemplateProfile) -> list[SlideProfile]:
    """The user template's own content pages (title + body / table / chart): what a constant design must look
    like. Cover, closing, dividers and big-statement title pages have other type sizes and are left out."""
    special = {profile.cover_slide_index, profile.closing_slide_index, *profile.section_slide_indices}
    return [s for s in usable_slides(profile) if not s.is_synthetic_layout and s.index not in special
            and not s.source_file and not is_section_separator(s) and _carries_content(s)]


def _borrow(role: str, table: dict) -> object | None:
    for r in _ROLE_FALLBACK.get(role, ["body"]):
        if r in table:
            return table[r]
    return None


class _Typography:
    """Maps a constant-template shape to the user template's typography for the same role."""

    def __init__(self, profile: TemplateProfile, constant_slides: list[SlideProfile]):
        own = _content_designs(profile) or [s for s in usable_slides(profile) if not s.is_synthetic_layout]
        self.sizes, self.faces = _type_stats(own)
        self.const_sizes, _ = _type_stats(constant_slides)
        self.theme = profile.theme_fonts
        log.info("User template typography (role -> size pt / font): %s",
                 {r: (self.sizes.get(r), self.faces.get(r)) for r in sorted(set(self.sizes) | set(self.faces))})

    def face(self, role: str) -> str:
        found = _borrow(role, self.faces)
        if found:
            return found
        return self.theme.get("major" if role in ("title", "subtitle") else "minor") or "Arial"

    def scale(self, role: str) -> float:
        """Size factor for a role: the user template's size over the constant template's, for the same role (or
        the nearest role both templates use); else the middle of the factors that are known."""
        for r in _ROLE_FALLBACK.get(role, ["body"]):
            if r in self.sizes and r in self.const_sizes and self.const_sizes[r] > 0:
                return self.sizes[r] / self.const_sizes[r]
        ratios = sorted(self.sizes[r] / self.const_sizes[r] for r in self.sizes
                        if r in self.const_sizes and self.const_sizes[r] > 0)
        return ratios[len(ratios) // 2] if ratios else 1.0

    def target_size(self, role: str, size: float) -> float:
        """New size of a paragraph of `role` that had `size` in the constant template. A headline role the user
        template has no example of (e.g. column headings) keeps its place in the constant design's hierarchy
        relative to the body text, measured against the body size every generated slide uses (FIT_BODY_PT) -
        so a column heading never ends up smaller than the text under it. Nothing but the title may be larger
        than the template's own title."""
        if role in ("title", "body") or any(r in self.sizes for r in _ROLE_FALLBACK.get(role, [])) \
                or not self.const_sizes.get("body"):
            scaled = size * self.scale(role)
        else:
            scaled = size * textfit_body_pt() / self.const_sizes["body"]
        ceiling = self.sizes.get("title")
        if role != "title" and ceiling:
            scaled = min(scaled, ceiling)
        # Readability floor: a constant design whose own body text is much larger than the user template's (e.g.
        # 20pt vs 10pt) would otherwise scale its labels / headings / side texts down to 6-7pt. No text is made
        # smaller than the user template's body size (or than it already was).
        floor = min(size, self.sizes.get("body") or textfit_body_pt())
        scaled = max(scaled, floor)
        return max(6.0, round(scaled * 2) / 2)


def _remeasure(shape: ShapeProfile, old_pt: float) -> None:
    """Capacity of a box after its text changed font / size: same usable area, new line height and
    characters per line (so the planner's slot budgets and the engine's fitting see the real room)."""
    cap, dom = shape.capacity, _dominant(shape)
    if cap is None or dom is None or old_pt <= 0:
        return
    ratio = dom.font_size_pt / old_pt
    cap.font_size_pt = round(cap.font_size_pt * ratio, 1)
    cap.line_height_pt = round(cap.line_height_pt * ratio, 2)
    try:
        cpl = fonts.chars_per_line(dom.font_name, cap.font_size_pt, cap.usable_width_pt, dom.bold)
    except Exception:                                # font lookup failed -> proportional estimate
        cpl = max(1, int(cap.chars_per_line / max(ratio, 0.01)))
    cap.chars_per_line = cpl
    if not cap.single_line:
        cap.max_lines = max(1, math.floor(cap.usable_height_pt / max(0.1, cap.line_height_pt)))
    cap.max_chars = max(1, math.floor(cpl * cap.max_lines * CAPACITY_SAFETY))


def _retype(slide: SlideProfile, typo: _Typography) -> list[tuple]:
    """Give every text shape of a constant design the user template's face and size for its role."""
    changes = []
    for shape in slide.shapes:
        if not shape.paragraphs or shape.cls == "master_field" or is_image_placeholder(shape):
            continue
        role, dom = _role(shape), _dominant(shape)
        old_pt = dom.font_size_pt
        face = typo.face(role)
        new_dom = typo.target_size(role, old_pt)
        factor = new_dom / old_pt if old_pt > 0 else 1.0
        for p in shape.paragraphs:
            p.font_name = face
            p.font_size_pt = max(6.0, round(p.font_size_pt * factor * 2) / 2)
        _remeasure(shape, old_pt)
        changes.append((shape.shape_id, role, old_pt, dom.font_size_pt, face))
    slide.retype_body_font = typo.face("body")
    slide.retype_table_scale = typo.scale("body")
    return changes


# ----------------------------------------------------------------------
# Footer / date / slide number: the user template's own
# ----------------------------------------------------------------------

def _field_reference(profile: TemplateProfile, target_prs, layout_part: str) -> int | None:
    """User template slide whose footer / date / slide-number placeholders a constant design takes over: a
    content slide on the same layout first, else the content slide whose layout is used most."""
    pool = _content_designs(profile)
    if not pool:
        return None
    slides = list(target_prs.slides)

    def has_fields(s: SlideProfile) -> bool:
        if not 0 < s.index <= len(slides):
            return False
        return any(ph.placeholder_format.type is not None and ph.placeholder_format.type.name in _MASTER_FIELD_PH
                   for ph in slides[s.index - 1].placeholders)

    usage = Counter(s.layout_part for s in pool)
    ordered = sorted(pool, key=lambda s: (s.layout_part != layout_part, not has_fields(s), -usage[s.layout_part],
                                          s.index))
    return ordered[0].index


# ----------------------------------------------------------------------
# Merge
# ----------------------------------------------------------------------

def merge_constant_designs(profile: TemplateProfile, template_path: Path) -> TemplateProfile:
    """Append the constant template's content slides to `profile` as extra content designs (see module header).
    A missing / unreadable constant template only logs a warning: the deck is then built from the user
    template alone, exactly as before."""
    if not _enabled():
        log.info("Constant template designs disabled (CONSTANT_TEMPLATE_ENABLED=false)")
        return profile
    json_path = _json_path()
    if not json_path.is_file():
        log.warning("Constant template profile not found (%s) -> only the user template's designs are used. "
                    "Run constant_template.py to create it.", json_path)
        return profile
    try:
        constant = TemplateProfile.model_validate_json(json_path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.warning("Constant template profile %s unreadable (%s) -> not used", json_path, exc)
        return profile
    pptx = _pptx_path(constant, json_path)
    if pptx is None:
        log.warning("Constant template .pptx for %s not found (recorded as %s; looked in %s) -> not used. Put the "
                    "file in one of those folders or set CONSTANT_TEMPLATE_PPTX.", json_path, constant.source_file,
                    [str(d) for d in SEARCH_DIRS])
        return profile
    if abs(constant.slide_width_emu - profile.slide_width_emu) > 0.01 * profile.slide_width_emu or \
            abs(constant.slide_height_emu - profile.slide_height_emu) > 0.01 * profile.slide_height_emu:
        log.warning("Constant template slide size %dx%d differs from the template's %dx%d -> its designs may be "
                    "placed off-slide; check the output", constant.slide_width_emu, constant.slide_height_emu,
                    profile.slide_width_emu, profile.slide_height_emu)

    protect_image_placeholders(constant)
    target_prs = Presentation(str(template_path))
    source_prs = Presentation(str(pptx))
    source_layout_names = {str(slide.slide_layout.part.partname): slide.slide_layout.name for slide in source_prs.slides}
    layouts = _target_layouts(target_prs, profile)
    usage: dict[str, int] = {}
    for s in profile.slides:
        usage[s.layout_part] = usage.get(s.layout_part, 0) + 1
    own_pages = _content_designs(profile)
    slide_area = target_prs.slide_width * target_prs.slide_height

    positions = _slides_by_id(source_prs, constant, pptx)
    source_slides = list(source_prs.slides)
    real = [s for s in constant.slides if not s.is_synthetic_layout]
    content_slides: list[tuple[SlideProfile, int]] = []
    skipped = []
    for s in sorted(real, key=lambda x: x.index):
        at = positions.get(s.slide_id)
        if s.analysis.exclude or s.hidden or _NOT_CONTENT.search(s.analysis.category or ""):
            skipped.append((s.index, s.analysis.category or "excluded"))
        elif is_section_separator(s) or not _carries_content(s) or _has_smartart_content(s):
            skipped.append((s.index, f"{s.analysis.category}: no fillable body (title / SmartArt / art only)"))
        elif at is None:
            skipped.append((s.index, f"{s.analysis.category}: slide no longer in {pptx.name}"))
        elif not _matches_slide(s, source_slides[at - 1]):
            skipped.append((s.index, f"{s.analysis.category}: slide {at} of {pptx.name} changed since profiling"))
        else:
            content_slides.append((s, at))
    typo = _Typography(profile, [s for s, _ in content_slides])

    base = INDEX_BLOCK * (max([s.index for s in profile.slides] + [0]) // INDEX_BLOCK + 1)
    added = []
    for s, at in content_slides:
        wants_title = any(x.cls == "content" and x.role == "title" for x in s.shapes)
        background = (s.analysis.background or "light").strip().lower()
        content_usage = Counter(x.layout_part for x in own_pages
                                if ((x.analysis.background or "light").strip().lower() == "dark") == (background == "dark"))
        layout = _bind_layout(source_layout_names.get(s.layout_part, s.layout_name), wants_title, background, layouts,
                              content_usage, usage, slide_area)
        merged = s.model_copy(deep=True)
        merged.source_file = str(pptx)
        merged.source_index = at                               # its position in the .pptx today
        merged.source_layout_part = s.layout_part
        merged.index = base + s.index
        merged.layout_name, merged.layout_part = layout.name, str(layout.part.partname)
        merged.render_png = merged.marked_png = ""            # renders of the constant deck are not kept
        # its own footer / date / slide number are replaced by the user template's (engine.adopt_master_fields)
        merged.shapes = [x for x in merged.shapes if x.placeholder_type not in _MASTER_FIELD_PH]
        merged.master_fields_from = _field_reference(profile, target_prs, merged.layout_part)
        changes = _retype(merged, typo)
        log.info("Constant slide %d (slide %d of the .pptx) -> design %d: retyped to the template's typography %s",
                 s.index, at, merged.index,
                 [(sid, role, f"{old:g}->{new:g}pt", face) for sid, role, old, new, face in changes])
        profile.slides.append(merged)
        added.append((merged.index, s.index, s.analysis.category, layout.name))
    log.info("Constant template %s: %d content design(s) added as template indices %s; skipped %s",
             pptx.name, len(added), [(i, f"constant slide {k}", cat, f"on layout '{lay}'") for i, k, cat, lay in added],
             skipped)
    return profile
