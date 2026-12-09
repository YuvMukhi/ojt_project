"""Title-page resolution.

Why a deterministic scan
------------------------
The old logic trusted only the vision analyst's `category` ("cover" / "title slide"). That failed on real
templates where:
  * the cover title is a free text box placed anywhere (bottom-left, centre, beside a photo) - not a
    title placeholder in the top-left corner;
  * the cover carries a template-user instruction box ("NOTE: Please update Month and Year...") which made
    the analyst classify the whole slide as "instructions" and EXCLUDE it - so the pipeline believed the
    template had no cover and built a bare stand-in instead.

`scan_cover(slide)` therefore looks at every text shape on the first visible slide, wherever it is, finds
the dominant title text (largest font, title placeholder, analyst role), and adds up cover evidence
(date field such as "Month Year", "Private and confidential", logo/hero picture, title-slide layout, little
body text, no bullets/tables/charts, ...). If the slide scores as a cover, it is used as-is: only the title,
subtitle and date text change (see engine.py / planner.py), every other shape stays byte-identical.

resolve_cover() runs once after the template profile exists (no LLM) and sets on the profile:
  cover_slide_index, cover_inferred, cover_detected_by,
  cover_title_shape_id, cover_subtitle_shape_id, cover_date_shape_ids, cover_note_shape_ids
"""

import re
from dataclasses import dataclass, field

from deckgen.catalog import usable_slides
from deckgen.log import get_logger
from deckgen.schemas import ShapeProfile, SlideProfile, TemplateProfile

log = get_logger(__name__)

_COVER_WORDS = ("cover", "title slide", "title page")
_TITLE_LAYOUT_NAME = re.compile(r"\b(title|cover)\b", re.IGNORECASE)
_TITLE_PH = {"TITLE", "CENTER_TITLE"}
_FOOTER_PH = {"FOOTER", "DATE", "SLIDE_NUMBER"}

COVER_SCORE_THRESHOLD = 70

_MONTHS = (r"jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t|tember)?|"
           r"oct(ober)?|nov(ember)?|dec(ember)?")
_DATE_RE = re.compile(
    rf"^\s*(month\s*(and\s*)?year|date|dd[./-]mm[./-]yy(yy)?|(\d{{1,2}}\s+)?({_MONTHS})[\s,.]+\d{{2,4}}|"
    rf"\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}|(19|20)\d{{2}}|q[1-4]\s*(19|20)\d{{2}})\s*$",
    re.IGNORECASE)
_NOTE_RE = re.compile(r"^\s*notes?\b|please (update|replace|delete|change|insert)|slide ?master|"
                      r"delete (this|before)|instructions?\b|guidance\b", re.IGNORECASE)
_FIXED_RE = re.compile(r"confidential|private|draft|copyright|©|all rights reserved|member firm|dttl|"
                       r"for internal use|proprietary|restricted", re.IGNORECASE)
_BRAND_RE = re.compile(r"^\s*deloitte\.?\s*$", re.IGNORECASE)
_AGENDA_RE = re.compile(r"^\s*(agenda|contents?|table of contents|index)\s*$", re.IGNORECASE)
_STRONG_NOTE_RE = re.compile(r"^\s*notes?\s*[:.\-]?|please (update|replace|delete|change|insert|add)|"
                             r"title (slide|page)|slide ?master|delete (this|before)", re.IGNORECASE)
_SPEAKER_COVER_RE = re.compile(r"\b(cover( slide| page)?|title (slide|page)|front page|opening slide)\b",
                               re.IGNORECASE)
_COVER_HINT_RE = re.compile(r"proposal|response|prepared for|presented to|submitted to|rfp|rfi|"
                            r"confidential|pitch|engagement", re.IGNORECASE)


# ----------------------------------------------------------------------
# Shape helpers
# ----------------------------------------------------------------------

def _is_title(shape) -> bool:
    return shape.cls == "content" and (shape.role == "title" or shape.placeholder_type in _TITLE_PH)


def _is_subtitle(shape) -> bool:
    return shape.placeholder_type == "SUBTITLE" or shape.role == "subtitle"


def _font(shape: ShapeProfile) -> float:
    sizes = [p.font_size_pt for p in shape.paragraphs if p.text.strip()]
    if not sizes:
        sizes = [p.font_size_pt for p in shape.paragraphs]
    return max(sizes) if sizes else 0.0


def _text(shape: ShapeProfile) -> str:
    return " ".join(shape.text.split())


def is_date_text(text: str) -> bool:
    return bool(text) and len(text) <= 40 and bool(_DATE_RE.match(text))


def is_note_text(text: str) -> bool:
    return bool(text) and bool(_NOTE_RE.search(text))


def is_fixed_text(text: str) -> bool:
    """Brand / confidentiality text that must never be overwritten on a cover."""
    t = text.strip()
    return bool(t) and (bool(_BRAND_RE.match(t)) or (len(t) <= 80 and bool(_FIXED_RE.search(t))))


def is_strong_note(text: str) -> bool:
    """A template-user note ("NOTE: 1. Please update Month and Year on Title Slide ...")."""
    return bool(text) and bool(_STRONG_NOTE_RE.search(text))


def _text_shapes(slide: SlideProfile) -> list[ShapeProfile]:
    return [s for s in slide.shapes if s.kind in ("text", "placeholder") and s.paragraphs
            and s.placeholder_type not in _FOOTER_PH and s.cls != "master_field"]


# ----------------------------------------------------------------------
# Whole-slide scan
# ----------------------------------------------------------------------

@dataclass
class CoverScan:
    score: float = 0.0
    is_cover: bool = False
    title: ShapeProfile | None = None
    subtitle: ShapeProfile | None = None
    dates: list[ShapeProfile] = field(default_factory=list)
    notes: list[ShapeProfile] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)


def _title_candidate(shapes: list[ShapeProfile]) -> ShapeProfile | None:
    """The cover title is the dominant text on the slide, wherever it is placed."""
    best, best_score = None, float("-inf")
    for s in shapes:
        text = _text(s)
        is_ph_title = s.placeholder_type in _TITLE_PH
        if not text and not is_ph_title:
            continue
        if text and (is_date_text(text) or is_note_text(text) or is_fixed_text(text) or len(text) > 160):
            continue
        if text and re.fullmatch(r"[\d\W]+", text):
            continue                                          # page numbers, ordinals
        score = _font(s) * 10
        score += 200 if is_ph_title else 0
        score += 120 if s.role == "title" else 0
        score += min(40, (s.bbox.w * s.bbox.h) / 1e11)        # mild preference for the bigger box
        if score > best_score:
            best, best_score = s, score
    return best


def _subtitle_candidate(shapes: list[ShapeProfile], title: ShapeProfile, slide_h: int) -> ShapeProfile | None:
    title_font = _font(title)
    best, best_score = None, float("-inf")
    for s in shapes:
        if s is title:
            continue
        text = _text(s)
        if text and (is_date_text(text) or is_note_text(text) or is_fixed_text(text) or len(text) > 220):
            continue
        explicit = s.placeholder_type == "SUBTITLE" or s.role == "subtitle"
        if not text and not explicit:
            continue
        font = _font(s)
        gap = min(abs(s.bbox.y - (title.bbox.y + title.bbox.h)), abs(title.bbox.y - (s.bbox.y + s.bbox.h)))
        near = gap <= 0.25 * slide_h
        if not explicit and not (near and 12 <= font < title_font and font >= 0.35 * title_font):
            continue
        score = (300 if explicit else 0) + font * 5 - gap / slide_h * 100
        if score > best_score:
            best, best_score = s, score
    return best


def scan_cover(slide: SlideProfile, slide_w: int, slide_h: int, is_first: bool) -> CoverScan:
    scan = CoverScan()
    shapes = _text_shapes(slide)
    if any(s.table or s.chart for s in slide.shapes) or any(s.kind == "smartart" for s in slide.shapes):
        scan.reasons.append("has table/chart/smartart -> not a cover")
        return scan

    scan.notes = [s for s in shapes if is_note_text(_text(s))]
    scan.dates = [s for s in shapes if is_date_text(_text(s))]
    body_shapes = [s for s in shapes if s not in scan.notes]
    title = _title_candidate(body_shapes)
    if title is None:
        scan.reasons.append("no title-like text")
        return scan
    scan.title = title

    def add(points: float, why: str) -> None:
        scan.score += points
        scan.reasons.append(f"{points:+.0f} {why}")

    strong = weak = 0
    title_font = _font(title)
    other_fonts = [_font(s) for s in body_shapes if s is not title and _text(s)]
    if is_first:
        add(40, "first slide of the template")
    if title_font >= 20:
        add(30, f"large title text ({title_font:.0f}pt) at x={100 * title.bbox.x / slide_w:.0f}%,"
                f" y={100 * title.bbox.y / slide_h:.0f}%")
    if other_fonts and title_font >= 1.4 * max(other_fonts):
        add(15, "title clearly dominates every other text")
    if any(s.placeholder_type == "CENTER_TITLE" for s in slide.shapes):
        add(40, "centre-title placeholder"); strong += 1
    if _TITLE_LAYOUT_NAME.search(slide.layout_name or "") and not re.search(r"title only|title and|content",
                                                                         slide.layout_name or "", re.I):
        add(25, f"layout name '{slide.layout_name}'"); strong += 1
    if any(w in slide.analysis.category.lower() for w in _COVER_WORDS):
        add(50, f"analyst category '{slide.analysis.category}'"); strong += 1
    if scan.dates:
        add(20, "date field (e.g. 'Month Year')"); strong += 1
    if any(is_fixed_text(_text(s)) for s in shapes):
        add(10, "brand/confidentiality line"); weak += 1
    if any(_COVER_HINT_RE.search(_text(s)) for s in shapes):
        add(10, "proposal/confidential wording"); weak += 1
    if any(s.kind == "picture" for s in slide.shapes):
        add(10, "logo / hero image"); weak += 1
    if slide.image_coverage_pct >= 0.2:
        add(10, f"image covers {slide.image_coverage_pct:.0%} of slide")
    if title.bbox.y > 0.2 * slide_h and title_font >= 20:
        add(10, "title placed away from the top band (typical cover composition)"); strong += 1

    body_chars = sum(len(_text(s)) for s in body_shapes if s is not title)
    bullets = sum(1 for s in body_shapes for p in s.paragraphs if p.has_bullet and p.text.strip())
    if _AGENDA_RE.match(_text(title)):
        add(-80, "title reads like an agenda/contents page")
    if body_chars > 450:
        add(-35, f"{body_chars} chars of body text")
    if bullets >= 4:
        add(-25, f"{bullets} bullet paragraphs")
    if slide.analysis.item_count >= 3:
        add(-20, f"{slide.analysis.item_count} repeating items")
    if len([s for s in body_shapes if _text(s)]) > 8:
        add(-20, "many separate text boxes")

    # a big first-slide heading alone is not enough: require one strong cover sign or two weak ones
    scan.is_cover = scan.score >= COVER_SCORE_THRESHOLD and (strong >= 1 or weak >= 2)
    if scan.is_cover:
        scan.subtitle = _subtitle_candidate(body_shapes, title, slide_h)
    return scan


def _apply_cover(profile: TemplateProfile, slide: SlideProfile, scan: CoverScan, detected_by: str,
                 inferred: bool = False) -> None:
    """Lock the slide in as THE cover (always a real slide copied from the template).

    inferred=False (a genuine cover): only title/subtitle/date are editable, everything else is preserved
                   byte-identical (exact-copy rule).
    inferred=True  (the template has no real cover, an existing slide is repurposed): title/subtitle/date
                   are filled, brand/confidentiality text, logos and pictures are kept, and any other old
                   topical text is cleared by the engine so nothing from the template leaks.
    """
    if slide.analysis.exclude:
        log.warning("Cover slide %d had been excluded by the analyst (%s) - re-enabled: it is the cover",
                    slide.index, slide.analysis.exclude_reason or "no reason")
    slide.analysis.exclude = False
    slide.analysis.exclude_reason = ""
    slide.analysis.has_title = True
    slide.analysis.item_count = 0
    slide.analysis.items_removable = False
    if not any(w in slide.analysis.category.lower() for w in _COVER_WORDS):
        slide.analysis.category = "cover"
    if not slide.analysis.purpose or "instruction" in slide.analysis.purpose.lower():
        slide.analysis.purpose = "Title page / cover of the presentation"

    for s in slide.shapes:
        if s is scan.title:
            s.cls, s.role = "content", "title"
        elif scan.subtitle is not None and s is scan.subtitle:
            s.cls, s.role = "content", "subtitle"
        elif s in scan.dates:
            s.cls, s.role = "content", "date"
        elif s in scan.notes:
            s.cls, s.role = "fixed", "instruction_note"
        elif is_fixed_text(_text(s)):
            s.cls = "fixed"                       # logo text, "Private and confidential" ...
            if s.role in ("title", "subtitle"):
                s.role = "other"
        elif s.cls == "content" or s.role in ("title", "subtitle"):
            if not inferred:
                s.cls = "fixed"                   # genuine cover: preserve everything else
            elif s.paragraphs:
                s.cls = "content"                 # stand-in: old topical text gets cleared
            if s.role in ("title", "subtitle"):
                s.role = "other"
        s.item_index = None

    profile.cover_slide_index = slide.index
    profile.cover_inferred = inferred
    profile.cover_detected_by = detected_by
    profile.cover_title_shape_id = scan.title.shape_id
    profile.cover_subtitle_shape_id = scan.subtitle.shape_id if scan.subtitle is not None else None
    profile.cover_date_shape_ids = [s.shape_id for s in scan.dates]
    profile.cover_note_shape_ids = [s.shape_id for s in scan.notes]
    log.info("Cover = template slide %d (%s%s, score %.0f). title=#%d %r | subtitle=%s | date=%s | notes=%s",
             slide.index, detected_by, ", repurposed" if inferred else "", scan.score, scan.title.shape_id,
             scan.title.text[:50], f"#{scan.subtitle.shape_id}" if scan.subtitle else "none",
             profile.cover_date_shape_ids, profile.cover_note_shape_ids)
    log.info("Cover evidence: %s", "; ".join(scan.reasons))


# ----------------------------------------------------------------------
# Speaker notes + instruction pages
# ----------------------------------------------------------------------

def read_speaker_notes(template_path) -> dict[int, str]:
    """{1-based slide index: speaker-notes text}. Read straight from the template so it also works with
    a cached profile (no cache invalidation needed)."""
    if not template_path:
        return {}
    try:
        from pptx import Presentation
        prs = Presentation(str(template_path))
    except Exception as exc:                        # missing/moved file: notes are only a bonus signal
        log.debug("Speaker notes not read (%s)", exc)
        return {}
    out = {}
    for i, sl in enumerate(prs.slides, start=1):
        if sl.has_notes_slide:
            out[i] = sl.notes_slide.notes_text_frame.text if sl.notes_slide.notes_text_frame else ""
    return out


def _is_instruction_page(slide: SlideProfile, scan: CoverScan, slide_w: int, slide_h: int) -> bool:
    """A 'how to use this template' page: the notes ARE the slide (lots of note text / note area)."""
    if not scan.notes:
        return False
    note_chars = sum(len(_text(s)) for s in scan.notes)
    note_area = sum(s.bbox.w * s.bbox.h for s in scan.notes) / max(1, slide_w * slide_h)
    return note_chars > 500 or note_area > 0.30


def _note_cover(slide: SlideProfile, scan: CoverScan, speaker: str, slide_w: int, slide_h: int) -> str | None:
    """Primary rule: a template note on the slide (or a speaker note calling it the cover/title slide)
    means this IS the cover - provided the slide has a title and is not itself an instruction page or a
    data slide. Returns the reason, or None."""
    if scan.title is None or any(s.table or s.chart for s in slide.shapes):
        return None
    if _is_instruction_page(slide, scan, slide_w, slide_h):
        return None
    strong = [s for s in scan.notes if is_strong_note(_text(s))]
    if strong:
        return f"template note on slide: {_text(strong[0])[:60]!r}"
    if speaker and _SPEAKER_COVER_RE.search(speaker):
        return f"speaker notes: {speaker.strip()[:60]!r}"
    return None


def _clearly_content(slide: SlideProfile, scan: CoverScan) -> bool:
    """True when a slide is obviously a content/data page and must not become the cover."""
    if scan.title is None or any(s.table or s.chart for s in slide.shapes):
        return True
    if any(s.kind == "smartart" for s in slide.shapes) or _AGENDA_RE.match(_text(scan.title)):
        return True
    body = [s for s in _text_shapes(slide) if s is not scan.title and s not in scan.notes]
    body_chars = sum(len(_text(s)) for s in body)
    bullets = sum(1 for s in body for p in s.paragraphs if p.has_bullet and p.text.strip())
    return body_chars > 450 or bullets >= 4 or slide.analysis.item_count >= 3


# ----------------------------------------------------------------------
# Stand-in scoring helpers
# ----------------------------------------------------------------------

def is_real_cover(slide: SlideProfile) -> bool:
    return not slide.is_synthetic_layout and any(w in slide.analysis.category.lower() for w in _COVER_WORDS)


def cover_score(slide: SlideProfile) -> float | None:
    """How well an existing design works as a title page; None = not eligible."""
    if slide.hidden or slide.is_synthetic_layout:
        return None
    content = [s for s in slide.shapes if s.cls == "content"]
    if any(s.table or s.chart for s in content):
        return None

    score = 0.0
    if any(s.placeholder_type == "CENTER_TITLE" for s in slide.shapes):
        score += 100                      # the classic title-slide placeholder
    if _TITLE_LAYOUT_NAME.search(slide.layout_name or ""):
        score += 60                       # layout is literally called "Title Slide" / "Cover"
    if any(_is_subtitle(s) for s in content):
        score += 40
    score += 30 * slide.image_coverage_pct
    if slide.analysis.background == "dark":
        score += 15
    category = slide.analysis.category.lower()
    if "section" in category:
        score += 25                       # a section divider is the closest existing design to a cover
    if "closing" in category:
        score -= 30                       # the closing slide needs its own design
    extra_text = sum(1 for s in content if not _is_title(s) and not _is_subtitle(s))
    score -= 10 * extra_text              # these get cleared; fewer is a cleaner cover
    score -= 10 * max(0, slide.analysis.item_count - 1)
    return score


# ----------------------------------------------------------------------
# Resolution
# ----------------------------------------------------------------------

COVER_SEARCH_SLIDES = 3   # a cover can sit behind a "how to use this template" page


def resolve_cover(profile: TemplateProfile, template_path=None) -> TemplateProfile:
    """Every generated deck opens on the user's OWN first template slide - always template slide 1, never a
    different slide, a stand-in or a blank layout.

    The whole-slide scan is still used, but only to find WHICH shapes on slide 1 are its title, subtitle,
    date field and template-user notes. Slide 1 is always treated as a genuine cover (exact-copy rule): only
    the title / subtitle / date text changes, every other shape stays byte-identical to the template.
    When slide 1 has no title-like text at all it is copied completely unchanged.
    """
    w, h = profile.slide_width_emu, profile.slide_height_emu
    real = [s for s in profile.slides if not s.is_synthetic_layout]
    if not real:
        log.error("Template has no slides - no cover can be copied")
        profile.cover_slide_index, profile.cover_inferred = None, False
        return profile

    first = min(real, key=lambda s: s.index)
    if first.hidden:
        log.warning("Template slide %d is hidden but is still the user's title slide -> used as the cover "
                    "(the copy is visible)", first.index)
    notes = read_speaker_notes(template_path or profile.source_file)
    scan = scan_cover(first, w, h, is_first=True)
    if scan.title is None:
        first.analysis.exclude = False
        profile.cover_slide_index, profile.cover_inferred = first.index, False
        profile.cover_detected_by = "first-slide (no title text)"
        profile.cover_title_shape_id = profile.cover_subtitle_shape_id = None
        profile.cover_date_shape_ids, profile.cover_note_shape_ids = [], []
        for s in first.shapes:                        # nothing may be filled or cleared on it
            if s.cls == "content":
                s.cls = "fixed"
        log.warning("Template slide %d has no title text; copied unchanged as the cover", first.index)
        return profile

    reason = _note_cover(first, scan, notes.get(first.index, ""), w, h)
    if scan.subtitle is None:
        scan.subtitle = _subtitle_candidate([x for x in _text_shapes(first) if x not in scan.notes], scan.title, h)
    if reason:
        scan.reasons.insert(0, reason)
        detected_by = "note"
    elif scan.is_cover:
        detected_by = "slide-scan"
    else:
        detected_by = "first-slide rule"
        log.info("Template slide %d scored %.0f as a cover; it is still the title slide (first-slide rule)",
                 first.index, scan.score)
    _apply_cover(profile, first, scan, detected_by)
    return profile


# ----------------------------------------------------------------------
# Closing (end / copyright) slide
# ----------------------------------------------------------------------

_LEGAL_RE = re.compile(r"deloitte refers to one or more|touche tohmatsu|\bdttl\b|member firms?\b|"
                       r"legally separate and independent|deloitte\.com/about|©|\(c\)\s*(19|20)\d{2}|copyright|"
                       r"all rights reserved", re.IGNORECASE)
_THANKS_RE = re.compile(r"^\s*(thank\s*you|thanks|questions\??|q\s*&\s*a|contact us|get in touch)\W*$", re.IGNORECASE)
_BRAND_LINE_RE = re.compile(r"^\s*deloitte\.?(\s+[a-z&]+){0,2}\s*$", re.IGNORECASE)   # "Deloitte.", "Deloitte Digital"
_CLOSING_CAT_RE = re.compile(r"closing|\bend(ing)? (slide|page)|back cover|thank|copyright|disclaimer|"
                             r"sign[- ]?off|outro", re.IGNORECASE)
CLOSING_SCORE_THRESHOLD = 60


def closing_score(slide: SlideProfile) -> tuple[float, list[str]]:
    """Evidence that `slide` is the template's end / copyright slide (no LLM; reads the template analyst's
    category too). The Deloitte closing slide carries the legal notice ("Deloitte refers to one or more of
    Deloitte Touche Tohmatsu Limited ...", "(c) 2025 ...") under the logo; a variant is the logo alone
    (e.g. "Deloitte Digital") or a short "Thank you"."""
    texts = [_text(s) for s in slide.shapes if s.kind in ("text", "placeholder") and s.text.strip()
             and s.placeholder_type not in _FOOTER_PH and s.cls != "master_field"]
    words = sum(len(t.split()) for t in texts)
    score, why = 0.0, []
    legal = [t for t in texts if _LEGAL_RE.search(t)]
    others = [t for t in texts if not _LEGAL_RE.search(t)]
    if sum(len(t) for t in legal) >= 200:              # the full legal notice, not a one-line footer
        score += 100
        why.append(f"legal / copyright notice ({sum(len(t) for t in legal)} chars)")
    elif legal:
        score += 30                                    # a short "(c) 2025 Deloitte ..." line: weak on its own
        why.append("short copyright line")
    if _CLOSING_CAT_RE.search(slide.analysis.category or "") or _CLOSING_CAT_RE.search(slide.analysis.purpose or ""):
        score += 60
        why.append(f"analyst: '{slide.analysis.category}'")
    if any(_THANKS_RE.match(t) for t in texts):
        score += 40
        why.append("thank-you / contact text")
    if sum(len(t.split()) for t in others) <= 6 and all(_BRAND_LINE_RE.match(t) for t in others) and (
            texts or any(s.kind == "picture" for s in slide.shapes)):
        score += 40
        why.append("logo-only slide")
    if any(s.table or s.chart for s in slide.shapes) or (not legal and words > 120):
        score -= 80
        why.append("carries tables / charts / body content")
    return score, why


def resolve_closing(profile: TemplateProfile) -> TemplateProfile:
    """The template's end / copyright slide always closes the generated deck, copied unchanged (layout, text,
    images, formatting). It is reserved for that role: no generated content is ever placed on its design.

    The last visible slide is the first guess, and it is checked (closing_score: legal / copyright notice,
    the analyst's 'closing' category, a thank-you or logo-only page). When a template has other slides after
    its end slide (appendix, instructions, a spare logo page), the slide with the strongest closing evidence
    is used instead; on a tie the later slide wins. With no evidence anywhere the last visible slide stays the
    closing, as before. A one-slide template has no closing."""
    real = sorted((s for s in profile.slides if not s.is_synthetic_layout), key=lambda s: s.index)
    visible = [s for s in real if not s.hidden] or real
    pool = [s for s in visible if s.index != profile.cover_slide_index]
    if not pool:
        profile.closing_slide_index = None
        log.info("Template has no separate last slide - no fixed closing slide")
        return profile
    last = pool[-1]
    if last is not real[-1] and real[-1].hidden:
        log.warning("Template's last slide %d is hidden -> last visible slide %d is the first closing guess",
                    real[-1].index, last.index)
    scored = {s.index: closing_score(s) for s in pool}
    for s in pool:
        if scored[s.index][0] > 0:
            log.info("Closing evidence for template slide %d: %.0f %s", s.index, *scored[s.index])
    bonus = lambda s: 20 if s is last else 0                                     # noqa: E731
    best = max(pool, key=lambda s: (scored[s.index][0] + bonus(s), s.index))
    if scored[best.index][0] + bonus(best) < CLOSING_SCORE_THRESHOLD:
        best = last
        log.warning("No slide looks like an end / copyright slide (best evidence %.0f) - the last visible "
                    "slide %d is the fixed closing slide", max(v[0] for v in scored.values()), last.index)
    elif best is not last:
        log.warning("Template's last slide %d is not the end / copyright slide (%s) -> slide %d is (%s)",
                    last.index, ", ".join(scored[last.index][1]) or "no closing evidence", best.index,
                    ", ".join(scored[best.index][1]))
    profile.closing_slide_index = best.index
    best.analysis.exclude = False
    log.info("Closing = template slide %d, appended unchanged as the final slide", best.index)
    return profile
