"""Capacity-aware text fitting.

The old engine forced every body box to 16 / 14.5 / 13.5 / 12.5pt with 12pt paragraph spacing,
regardless of how big the box is. That looks great on a slide with one large text area, but on a
4-column / card design each column is narrow, the text wraps into many more lines than the box holds
and runs into the column, card or footer below / beside it.

`fit_text()` keeps that preferred look whenever it fits and only degrades when it must:
  1. preferred size (body: one deck-wide size FIT_BODY_PT, default 14pt, so the body level of the typography
     hierarchy is the same on every slide; titles/headings/labels: the template's own size)
  2. smaller sizes in 0.5pt steps, tighter line/paragraph spacing, down to a floor
     (body FIT_MIN_BODY_PT, default 10pt - or the template's own size when the designer used smaller text;
     headlines 60% of the template size, never below 10pt)
  3. only then shorten the text - whole trailing sentences first (no ellipsis needed), then trailing
     words ("..."), then trailing paragraphs - until it fits.

The geometry comes from the template profile (ShapeProfile.capacity: usable width/height after insets,
indent and - for auto-growing boxes - the room down to the next shape below), so "fits" means it stays
inside the area the template designer gave that text.
"""

import math
import os
import re
from dataclasses import dataclass, field

from deckgen import fonts
from deckgen.log import get_logger
from deckgen.schemas import ShapeProfile

log = get_logger(__name__)

HEADLINE_ROLES = {"title", "subtitle", "heading", "label", "number", "kpi_value", "date", "caption"}
HEIGHT_SAFETY = 0.94          # leave a little air at the bottom of every box
WIDTH_SAFETY = 0.97           # renderers differ slightly in glyph advance widths
LINE_FACTOR = 1.2             # single line spacing ~ 1.2 x font size
STEP_PT = 0.5
MAX_TRIM_STEPS = 400


def _min_body_pt() -> float:
    try:
        return float(os.environ.get("FIT_MIN_BODY_PT") or 10)
    except ValueError:
        return 10.0


def _body_pt() -> float:
    try:
        return float(os.environ.get("FIT_BODY_PT") or 14)
    except ValueError:
        return 14.0


def _allow_trim() -> bool:
    return (os.environ.get("FIT_ALLOW_SHORTEN") or "true").strip().lower() in {"1", "true", "yes", "y"}


@dataclass
class FitResult:
    texts: list[str]                      # possibly shortened paragraph texts
    sizes_pt: list[float] | None          # explicit size per paragraph, None = keep template size
    line_spacing_pct: int | None          # explicit lnSpc, None = keep template spacing
    space_after_pt: float | None          # explicit spcAft, None = keep template spacing
    justify: bool
    headline: bool
    scale: float                          # final size relative to the template prototype sizes
    spacing_index: int = 0                # 0 = preferred spacing, higher = tighter
    shortened: bool = False
    notes: list[str] = field(default_factory=list)


def _plain(text: str) -> str:
    return " ".join(text.replace("**", "").split())


def _body_tier(paragraphs: list[str]) -> tuple[float, float]:
    """The preferred body look: size + space-after in pt. One size for the whole deck (FIT_BODY_PT) - the old
    per-slide tiers (16 / 14.5 / 13.5 / 12.5pt by amount of text) made body text a different size on every
    slide. Only the paragraph spacing still adapts to the number of paragraphs."""
    n = len(paragraphs)
    return _body_pt(), (10.0 if n <= 4 else 8.0 if n <= 7 else 6.0)


BODY_ROLES = {"body", "bullets", "quote"}


def is_headline(shape: ShapeProfile) -> bool:
    if shape.role in HEADLINE_ROLES:
        return True
    if shape.role in BODY_ROLES:
        return False
    if shape.capacity is not None and shape.capacity.single_line:
        return True
    dominant = max(shape.paragraphs, key=lambda p: len(p.text)) if shape.paragraphs else None
    return dominant is not None and dominant.font_size_pt >= 20


class _Measurer:
    """`template_spacing`: the paragraphs keep the template's own space before / after (headlines and text
    that is not refitted) - it is counted. Otherwise the fit's space_after is the only paragraph spacing (the
    engine sets space-before to 0 on fitted paragraphs)."""

    def __init__(self, shape: ShapeProfile, template_spacing: bool = False):
        self.shape = shape
        self.template_spacing = template_spacing
        self.cap = shape.capacity
        self.width = self.cap.usable_width_pt * WIDTH_SAFETY
        self.height = self.cap.usable_height_pt * HEIGHT_SAFETY
        self.cache: dict = {}

    def lines(self, text: str, proto, size: float) -> int:
        plain = _plain(text)
        bold = proto.bold or plain != text.strip() or bool(re.match(r"^[A-Z][\w\s\-/]{1,35}:\s", plain))
        key = (plain, proto.font_name, round(size, 2), bold, proto.italic)
        if key not in self.cache:
            if not plain:
                self.cache[key] = 1
            elif not self.shape.wrap:
                try:
                    width = fonts.text_width_pt(plain, proto.font_name, size, bold, proto.italic)
                except Exception:          # font lookup failed -> rough estimate
                    width = len(plain) * size * 0.52
                self.cache[key] = 1 if width <= self.width else 10_000
            else:
                try:
                    self.cache[key] = len(fonts.wrap_lines(plain, proto.font_name, size, self.width, bold,
                                                           proto.italic))
                except Exception:
                    cpl = max(1, int(self.width / (size * 0.52)))
                    self.cache[key] = max(1, math.ceil(len(plain) / cpl))
        return self.cache[key]

    def height_needed(self, texts, protos, sizes, line_factor, space_after) -> float:
        total = 0.0
        for i, (t, proto, size) in enumerate(zip(texts, protos, sizes)):
            total += self.lines(t, proto, size) * size * line_factor
            if self.template_spacing:
                if i > 0:
                    total += getattr(proto, "space_before_pt", 0.0)
                if i < len(texts) - 1:
                    total += max(space_after, getattr(proto, "space_after_pt", 0.0))
            elif i < len(texts) - 1:
                total += space_after
        return total

    def fits(self, texts, protos, sizes, line_factor, space_after) -> bool:
        if not self.shape.wrap:
            if any(self.lines(t, p, s) > 1 for t, p, s in zip(texts, protos, sizes)):
                return False
        return self.height_needed(texts, protos, sizes, line_factor, space_after) <= self.height


def _shorten_once(texts: list[str]) -> tuple[list[str], bool]:
    """One shortening step on the longest paragraph. Returns (texts, changed)."""
    if not texts:
        return texts, False
    texts = list(texts)
    idx = max(range(len(texts)), key=lambda i: len(texts[i]))
    t = texts[idx].rstrip()
    t_core = t[:-1].rstrip() if t.endswith("…") else t
    sentences = re.split(r"(?<=[.!?;])\s+", t_core)
    if len(sentences) > 1 and not t.endswith("…"):
        kept = " ".join(sentences[:-1]).rstrip()
        texts[idx] = (kept[:-1] + ".") if kept.endswith(";") else kept
        return texts, True
    words = t_core.split()
    if len(words) > 4:
        cut = " ".join(words[:-1]).rstrip(" ,;:-–—(")
        if cut.count("**") % 2:
            cut = cut.replace("**", "")
        texts[idx] = cut + "…"
        return texts, True
    if len(texts) > 1:
        return texts[:-1], True
    if len(words) > 1:
        texts[idx] = " ".join(words[:-1]).rstrip(" ,;:-") + "…"
        return texts, True
    return texts, False


def fit_text(shape: ShapeProfile | None, texts: list[str], style_refs: list[int],
             max_scale: float | None = None, min_spacing_index: int = 0) -> FitResult | None:
    """Plan sizes/spacing (and, if unavoidable, shorter text) so `texts` fit inside `shape`'s box.
    Returns None when the shape has no measurable capacity (then the caller keeps template formatting)."""
    if shape is None or shape.capacity is None or not shape.paragraphs or not texts:
        return None
    if not any(t.strip() for t in texts):
        return None

    cap = shape.capacity
    protos = [shape.paragraphs[min(max(r, 0), len(shape.paragraphs) - 1)] for r in style_refs]
    dominant = max(shape.paragraphs, key=lambda p: len(p.text))
    dom_pt = max(1.0, dominant.font_size_pt)
    autofit_scale = cap.font_size_pt / dom_pt if cap.font_size_pt else 1.0
    headline = is_headline(shape)
    m = _Measurer(shape, template_spacing=headline)

    if headline:
        start_scale = autofit_scale
        start_pt = dom_pt * start_scale
        min_scale = max(0.6 * start_pt, min(start_pt, 10.0)) / dom_pt
        line_factor = max(1.0, cap.line_height_pt / max(0.1, cap.font_size_pt))
        spacing = [(line_factor, 0.0, None, None)]
        justify = False
    else:
        tier_pt, tier_after = _body_tier([_plain(t) for t in texts])
        start_scale = tier_pt / dom_pt
        # never force text larger than the designer's own size for this box, never below a readable floor
        min_scale = min(start_scale, min(_min_body_pt(), dom_pt) / dom_pt)
        spacing = [(LINE_FACTOR * 1.15, tier_after, 115000, tier_after),
                   (LINE_FACTOR * 1.0, max(3.0, tier_after * 0.5), 100000, max(3.0, tier_after * 0.5)),
                   (LINE_FACTOR * 0.95, 2.0, 95000, 2.0)]
        justify = True
    if max_scale is not None:
        start_scale = min(start_scale, max_scale)
        min_scale = min(min_scale, start_scale)
    spacing = [(i, spc) for i, spc in enumerate(spacing)]
    spacing = spacing[min(min_spacing_index, len(spacing) - 1):]

    def sizes_for(scale: float) -> list[float]:
        return [round(p.font_size_pt * scale * 2) / 2 for p in protos]

    def scales():
        steps = max(0, int(round((start_scale - min_scale) * dom_pt / STEP_PT)))
        for i in range(steps + 1):
            yield start_scale - i * STEP_PT / dom_pt

    def result(cur_texts, scale, ispc, shortened=False, notes=None):
        idx, (_, after, ln_pct, after_pt) = ispc
        explicit = (not headline) or abs(scale - 1.0) > 1e-3
        return FitResult(texts=cur_texts, sizes_pt=sizes_for(scale) if explicit else None,
                         line_spacing_pct=ln_pct, space_after_pt=after_pt, justify=justify, headline=headline,
                         scale=scale, spacing_index=idx, shortened=shortened, notes=notes or [])

    # Try every (size, spacing) combination from least to most compromise: shrinking the font by 1.5pt
    # costs about as much as one notch tighter spacing, so the look degrades evenly.
    candidates = sorted(((round((start_scale - sc) * dom_pt, 2) + 1.5 * (ispc[0] - spacing[0][0]), -sc, ispc[0])
                         for sc in scales() for ispc in spacing))
    by_idx = dict(spacing)
    for _, neg_scale, idx in candidates:
        scale = -neg_scale
        if m.fits(texts, protos, sizes_for(scale), by_idx[idx][0], by_idx[idx][1]):
            return result(list(texts), scale, (idx, by_idx[idx]))

    # Still too long at the smallest acceptable size: shorten the text.
    floor_scale = min_scale
    floor_ispc = spacing[-1]
    floor_spc = floor_ispc[1]
    sizes = sizes_for(floor_scale)
    cur = list(texts)
    if not _allow_trim():
        log.warning("Shape #%d: text needs more room than the box has even at %.1fpt "
                    "(FIT_ALLOW_SHORTEN=false, left as is)", shape.shape_id, sizes[0])
        return result(cur, floor_scale, floor_ispc)
    original_chars = sum(len(t) for t in cur)
    for _ in range(MAX_TRIM_STEPS):
        cur, changed = _shorten_once(cur)
        cur_protos = protos[:len(cur)]
        if m.fits(cur, cur_protos, sizes[:len(cur)], floor_spc[0], floor_spc[1]):
            break
        if not changed:
            break
    # With less text, a larger size may fit again - take the largest that does.
    cur_protos = protos[:len(cur)]
    best_scale = floor_scale
    for scale in scales():
        if m.fits(cur, cur_protos, sizes_for(scale)[:len(cur)], floor_spc[0], floor_spc[1]):
            best_scale = scale
            break
    note = (f"shortened {original_chars} -> {sum(len(t) for t in cur)} chars to fit "
            f"{cap.usable_width_pt:.0f}x{cap.usable_height_pt:.0f}pt box")
    log.warning("Shape #%d (%s): %s", shape.shape_id, shape.role, note)
    res = result(cur, best_scale, floor_ispc, shortened=True, notes=[note])
    res.texts = cur
    return res
