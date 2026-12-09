"""Text-collision guard: no generated text overlaps or touches other text, without moving any shape.

Why not move boxes
------------------
Template text boxes often overlap or touch (a title box running into the subtitle box, a heading sitting
inside the top of a body box, a label in the middle of a text area). Moving or resizing those boxes breaks
the design: the text drifts away from its card, bar, icon, line or photo. So this guard never changes any
shape's position or size, and never touches pictures, photos, image slots, groups, lines or art.

What it does instead
--------------------
Each text gets its own vertical band INSIDE its own box, and the text is fitted to that band:
  1. measure where every visible text really sits after fitting (font, wrapping width, line spacing,
     vertical anchor top / middle / bottom, text insets) - filled texts and the template text that stays;
  2. for every two texts in the same column (their boxes share enough width) whose text would overlap or
     come closer than TEXT_GAP_PT (default 6pt): shift the filled text away inside its own box - the lower
     text down, the upper text up - by raising that box's top / bottom text inset (bodyPr tIns / bIns).
     The box, its fill, outline and every other shape stay exactly where the designer put them;
  3. when a box has no spare room for that, its band is reduced and the text is fitted again into the
     smaller band (smaller size / tighter spacing, then shortening - the normal textfit rules);
  4. template text that stays (labels, image-slot text, footers) and rotated / vertical text never move:
     filled text makes room around them. When such a label sits INSIDE a text area (a CV's "Relevant
     Experience" label in the middle of the body box), the text flows around it: the paragraphs that fit
     go above the label and the next paragraph starts below it (space-before on that paragraph).
Repeated until nothing collides (or nothing more can be done, which is logged).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from lxml import etree

from deckgen.log import get_logger
from deckgen.ooxml import EMU_PER_PT, NS
from deckgen.schemas import ShapeProfile
from deckgen import fonts
from deckgen.textfit import LINE_FACTOR, FitResult, _Measurer, _plain

log = get_logger(__name__)

A = "{%s}" % NS["a"]
DEFAULT_TB_INSET = 45720                 # OOXML default top / bottom text inset (0.05in)
MIN_LANE_SHARE = 0.2                     # boxes overlapping by >= 20% of the narrower width share a column
MIN_LANE_EMU = 12 * EMU_PER_PT           # ... and by at least 12pt
MAX_ROUNDS = 6


def _gap_emu() -> int:
    try:
        return int(max(0.0, float(os.environ.get("TEXT_GAP_PT") or 6)) * EMU_PER_PT)
    except ValueError:
        return 6 * EMU_PER_PT


# ----------------------------------------------------------------------
# Text body properties (own value, else inherited from the layout / master placeholder)
# ----------------------------------------------------------------------

def _body_pr(element):
    return element.find(".//p:txBody/a:bodyPr", NS) if element is not None else None


def _inherited(shape_obj, attr: str):
    """bodyPr attribute of a slide shape, following placeholder inheritance (slide -> layout -> master)."""
    seen = 0
    while shape_obj is not None and seen < 3:
        body = _body_pr(shape_obj._element)
        if body is not None and body.get(attr) is not None:
            return body.get(attr)
        if not getattr(shape_obj, "is_placeholder", False):
            return None
        try:
            shape_obj = shape_obj._base_placeholder
        except Exception:
            return None
        seen += 1
    return None


@dataclass
class _Text:
    shape: ShapeProfile
    element: object
    filled: bool
    adjustable: bool
    anchor: str              # "t" | "ctr" | "b"
    grows: bool              # 'resize shape to fit text': text always starts at the top
    box_top: int
    box_bottom: int
    ti: int                  # template top / bottom text inset (EMU)
    bi: int
    x0: int
    x1: int
    whole: bool = False      # rotated / vertical / unmeasurable text: the whole box counts as text
    top: int = 0             # current band (EMU) - starts as the box
    bottom: int = 0
    need: int = 0            # text height (EMU), insets excluded
    tx0: int = 0             # horizontal extent of the text itself (a short one-line title is not as
    tx1: int = 0             # wide as its box)
    hole: tuple[int, int] | None = None     # a fixed label inside the band that the text flows around
    hole_id: int = 0
    trim: int = 0            # extra room taken off after a flow-around overflowed
    split: tuple[int, int, int] | None = None   # (first paragraph below the label, its space-before, height below)

    def content(self) -> tuple[int, int]:
        if self.split is not None and self.hole is not None:
            return self.top + self.ti, self.hole[1] + self.split[2]
        if self.grows or self.anchor == "t":
            start = self.top + self.ti
        elif self.anchor == "b":
            start = self.bottom - self.bi - self.need
        else:
            start = (self.top + self.ti + self.bottom - self.bi - self.need) // 2
        return start, start + self.need

    @property
    def room(self) -> int:
        hole = self.hole[1] - self.hole[0] if self.hole is not None else 0
        return self.bottom - self.top - self.ti - self.bi - hole - self.trim


def _footprint(shape: ShapeProfile) -> tuple[int, int, int, int]:
    """Axis-aligned slide area of the shape (x0, x1, y0, y1); a 90 / 270 degree rotation swaps w and h."""
    b = shape.bbox
    if round(shape.rotation) % 180 == 90:
        cx, cy = b.x + b.w // 2, b.y + b.h // 2
        return cx - b.h // 2, cx + b.h // 2, cy - b.w // 2, cy + b.w // 2
    return b.x, b.x + b.w, b.y, b.y + b.h


def _height_emu(shape: ShapeProfile, texts: list[str], refs: list[int],
                fit: FitResult | None) -> tuple[int, int | None] | None:
    """(height, width) of the text as it will be rendered - the same measurement textfit uses. The width is
    the widest line when every paragraph is one line, None when the text wraps (it then spans the box).
    None if not measurable."""
    cap = shape.capacity
    if cap is None or not shape.paragraphs or not texts:
        return None
    protos = [shape.paragraphs[min(max(r, 0), len(shape.paragraphs) - 1)] for r in refs][:len(texts)]
    dominant = max(shape.paragraphs, key=lambda p: len(p.text))
    if fit is not None:
        sizes = fit.sizes_pt or [p.font_size_pt * fit.scale for p in protos]
        line = LINE_FACTOR * fit.line_spacing_pct / 100000 if fit.line_spacing_pct else \
            max(1.0, cap.line_height_pt / max(0.1, cap.font_size_pt))
        after = fit.space_after_pt or 0.0
    else:
        scale = cap.font_size_pt / max(1.0, dominant.font_size_pt) if cap.font_size_pt else 1.0
        sizes = [p.font_size_pt * scale for p in protos]
        line = max(1.0, cap.line_height_pt / max(0.1, cap.font_size_pt))
        after = 0.0
    try:
        m = _Measurer(shape, template_spacing=fit is None or fit.space_after_pt is None)
        height = m.height_needed(texts, protos, sizes[:len(protos)], line, after)
        width = None
        if all(m.lines(t, p, z) == 1 for t, p, z in zip(texts, protos, sizes)):
            width = max(fonts.text_width_pt(_plain(t), p.font_name, z, p.bold, p.italic)
                        for t, p, z in zip(texts, protos, sizes))
    except Exception:
        return None
    return int(height * EMU_PER_PT), (int(width * EMU_PER_PT) if width is not None else None)


def _paragraph_heights(shape: ShapeProfile, texts: list[str], refs: list[int],
                       fit: FitResult | None) -> list[tuple[int, int]]:
    """(height, space after) per paragraph in EMU, measured like textfit does."""
    cap = shape.capacity
    protos = [shape.paragraphs[min(max(r, 0), len(shape.paragraphs) - 1)] for r in refs][:len(texts)]
    sizes = (fit.sizes_pt or [p.font_size_pt * fit.scale for p in protos]) if fit is not None else \
        [p.font_size_pt for p in protos]
    line = LINE_FACTOR * fit.line_spacing_pct / 100000 if fit is not None and fit.line_spacing_pct else \
        max(1.0, cap.line_height_pt / max(0.1, cap.font_size_pt))
    after = (fit.space_after_pt or 0.0) if fit is not None else 0.0
    if fit is None or fit.space_after_pt is None:             # the template's own paragraph spacing stays
        m = _Measurer(shape, template_spacing=True)
        return [(int((m.lines(t, p, z) * z * line + (p.space_before_pt if i else 0.0)) * EMU_PER_PT),
                 int(max(after, p.space_after_pt) * EMU_PER_PT)) for i, (t, p, z) in enumerate(zip(texts, protos, sizes))]
    m = _Measurer(shape)
    return [(int(m.lines(t, p, z) * z * line * EMU_PER_PT), int(after * EMU_PER_PT))
            for t, p, z in zip(texts, protos, sizes)]


def _plan_split(it: _Text, texts: list[str], refs: list[int], fit: FitResult | None) -> None:
    """Flow `it`'s paragraphs around its hole: as many as fit above it, the rest start below it."""
    it.split = None
    start = it.top + it.ti
    heights = _paragraph_heights(it.shape, texts, refs, fit)
    acc, k = 0, 0
    for h, after in heights:
        if acc + h > it.hole[0] - start:
            break
        acc, k = acc + h + after, k + 1
    if k == len(heights):                            # everything fits above the label
        return
    if k == 0:                                       # nothing fits above: the whole text starts below it
        it.top = max(it.top, it.hole[1] - it.ti)
        it.hole = None
        return
    below = sum(h + a for h, a in heights[k:]) - heights[-1][1]
    it.split = (k, it.hole[1] - (start + acc), below)
    overflow = below - (it.bottom - it.bi - it.hole[1])
    if overflow > 0:                                 # fit again with that much less room
        it.trim += overflow + int(2 * EMU_PER_PT)


def _collect(sld, slide, slide_profile, text_fills, kept_ids: set[int]) -> list[_Text]:
    from deckgen.engine import _shape_element      # local import: engine imports this module

    objects = {s.shape_id: s for s in slide.shapes} if slide is not None else {}
    filled = {tf.shape_id for tf in text_fills}
    out = []
    for shape in slide_profile.shapes:
        if shape.shape_id not in filled and shape.shape_id not in kept_ids:
            continue
        if shape.kind not in ("text", "placeholder") or not shape.paragraphs:
            continue
        if shape.shape_id not in filled and not shape.text.strip():
            continue
        element = _shape_element(sld, shape.shape_id)
        if element is None or element.find("p:txBody", NS) is None:
            continue
        x0, x1, y0, y1 = _footprint(shape)
        if x1 <= x0 or y1 <= y0:
            continue
        body = _body_pr(element)
        obj = objects.get(shape.shape_id)

        def attr(name, default):
            value = body.get(name) if body is not None else None
            if value is None and obj is not None:
                value = _inherited(obj, name)
            return value if value is not None else default

        rotated = round(shape.rotation) % 180 != 0 or attr("vert", "horz") not in ("horz", "")
        anchor = {"t": "t", "b": "b", "ctr": "ctr", "just": "t", "dist": "t"}.get(attr("anchor", "t"), "t")
        grows = bool(shape.capacity and shape.capacity.grows_with_text)
        bottom = y1
        if grows and shape.capacity is not None:   # grows down to its profiled limit
            bottom = max(y1, y0 + int((shape.capacity.usable_height_pt + shape.capacity.vertical_insets_pt)
                                      * EMU_PER_PT))
        item = _Text(shape=shape, element=element, filled=shape.shape_id in filled,
                     adjustable=shape.shape_id in filled and not rotated and shape.capacity is not None,
                     anchor=anchor, grows=grows, box_top=y0, box_bottom=y1,
                     ti=int(attr("tIns", DEFAULT_TB_INSET)), bi=int(attr("bIns", DEFAULT_TB_INSET)),
                     x0=x0, x1=x1, top=y0, bottom=bottom)
        if rotated:                                 # rotated / vertical text: the whole box is taken
            item.whole, item.adjustable, item.anchor, item.ti, item.bi = True, False, "t", 0, 0
        out.append(item)
    return out


def _measure(items: list[_Text], fills: dict, fits: dict) -> None:
    for it in items:
        if it.whole:
            it.need = max(0, it.bottom - it.top - it.ti - it.bi)
            continue
        if it.filled:
            tf = fills[it.shape.shape_id]
            fit = fits.get(it.shape.shape_id)
            texts = fit.texts if fit is not None else [p.text for p in tf.paragraphs]
            refs = [p.style_ref for p in tf.paragraphs]
        else:
            fit, texts, refs = None, [p.text for p in it.shape.paragraphs], list(range(len(it.shape.paragraphs)))
        measured = _height_emu(it.shape, texts, refs, fit)
        it.tx0, it.tx1 = it.x0, it.x1
        if measured is None:                        # not measurable: assume the whole box is text
            it.whole, it.adjustable, it.anchor = True, False, "t"
            it.need = max(0, it.bottom - it.top - it.ti - it.bi)
            continue
        it.need, width = measured
        if it.hole is not None:
            _plan_split(it, texts, refs, fit)
        if width is not None:                       # one-line text: only where the line really is
            align = (it.shape.paragraphs[0].alignment or "").lower()
            width = min(it.x1 - it.x0, width + 2 * 91440)
            if "ctr" in align or "center" in align:
                mid = (it.x0 + it.x1) // 2
                it.tx0, it.tx1 = mid - width // 2, mid + width // 2
            elif align.startswith("r"):
                it.tx0 = it.x1 - width
            else:
                it.tx1 = it.x0 + width


def _same_column(a: _Text, b: _Text) -> bool:
    a0, a1 = (a.tx0, a.tx1) if a.tx1 > a.tx0 else (a.x0, a.x1)
    b0, b1 = (b.tx0, b.tx1) if b.tx1 > b.tx0 else (b.x0, b.x1)
    overlap = min(a1, b1) - max(a0, b0)
    return overlap >= MIN_LANE_EMU and overlap >= MIN_LANE_SHARE * min(a1 - a0, b1 - b0)


def _find_hole(it: _Text, items: list[_Text], gap: int) -> _Text | None:
    """A fixed text (label) inside `it`'s text area, with room for a line of text above and below it."""
    if not it.adjustable or it.hole is not None or (it.anchor != "t" and not it.grows):
        return None
    line = int(it.shape.capacity.line_height_pt * EMU_PER_PT)
    start, end = it.content()
    for other in items:
        if other is it or other.adjustable or not _same_column(it, other):
            continue
        o0, o1 = other.content()
        if start + line <= o0 - gap and o1 + gap + line <= it.bottom - it.bi and end > o0 - gap:
            return other
    return None


def _resolve_pair(up: _Text, low: _Text, gap: int) -> tuple[bool, list[str]]:
    """Make `up`'s text end at least `gap` above `low`'s text by moving filled text inside its own box
    (never the box). Anchors stay as the designer set them; only the band (text insets) changes.
    Returns (changed, notes)."""
    u0, u1 = up.content()
    l0, l1 = low.content()
    if u1 + gap <= l0:
        return False, []
    low_max = low.bottom - low.bi - low.need         # the lowest its text can start inside its box
    up_min = up.top + up.ti + up.need               # the highest its text can end inside its box
    # 1. the lower text moves down inside its own box
    if low.adjustable and low.anchor != "b" and u1 + gap <= low_max:
        shift = u1 + gap - l0
        low.top = max(low.top, low.top + (shift if low.anchor == "t" or low.grows else 2 * shift))
        return True, [f"#{low.shape.shape_id} text {shift / EMU_PER_PT:.0f}pt lower"]
    # 2. the upper text moves up inside its own box (the lower one as far down as it can go first)
    start = l0
    if low.adjustable and low.anchor != "b" and low_max > l0:
        start = low_max
    if up.adjustable and up.anchor != "t" and not up.grows and start - gap >= up_min:
        shift = u1 - (start - gap)
        up.bottom = min(up.bottom, up.bottom - (shift if up.anchor == "b" else 2 * shift))
        if start != l0:
            low.top = max(low.top, low.top + (start - l0) * (1 if low.anchor == "t" or low.grows else 2))
        return True, [f"#{up.shape.shape_id} text {shift / EMU_PER_PT:.0f}pt higher"]
    # 3. not enough room for both: each gets a smaller band and its text is fitted again
    lo = up.top + up.ti if up.adjustable else u1 + gap
    hi = low.bottom - low.bi if low.adjustable else l0 - gap
    if up.adjustable and low.adjustable:
        if hi - lo - gap <= 0:
            return False, []
        # A text that only reaches the next box because it grew / overflowed is kept to its own box.
        # Where the boxes really overlap, the shorter text (a title, heading or label) keeps all the room
        # it needs and the longer one (body text, which can take a smaller size more easily) gives way;
        # only when the shorter one would need more than half the room is it split by amount of text.
        span = hi - lo - gap
        if low.box_top >= up.box_bottom:
            cut = low.box_top - gap // 2
        elif min(up.need, low.need) <= span // 2:      # ... but only inside its own drawn box
            cut = min(lo + up.need, up.box_bottom - up.bi) + gap // 2 if up.need <= low.need else \
                max(hi - low.need, low.box_top + low.ti) - gap // 2
        else:
            cut = lo + int(span * up.need / max(1, up.need + low.need)) + gap // 2
        cut = min(max(cut, lo + gap // 2), hi - gap // 2)
        up.bottom = min(up.bottom, cut - gap // 2 + up.bi)
        low.top = max(low.top, cut + gap - gap // 2 - low.ti)
        return True, [f"#{up.shape.shape_id} / #{low.shape.shape_id} split at {cut / EMU_PER_PT:.0f}pt"]
    if hi - lo <= 0:
        return False, []
    if up.adjustable:
        up.bottom = min(up.bottom, hi + up.bi)
        return True, [f"#{up.shape.shape_id} kept above #{low.shape.shape_id}"]
    low.top = max(low.top, lo - low.ti)
    return True, [f"#{low.shape.shape_id} kept below #{up.shape.shape_id}"]


def _capped(it: _Text) -> ShapeProfile:
    """Profile copy whose capacity is the band, for refitting."""
    shape = it.shape.model_copy(deep=True)
    usable = max(1.0, it.room / EMU_PER_PT)
    cap = shape.capacity
    if usable < cap.usable_height_pt:
        cap.usable_height_pt = round(usable, 1)
        cap.max_lines = max(1, int(usable // max(0.1, cap.line_height_pt)))
        cap.single_line = cap.single_line or cap.max_lines == 1
    return shape


def _write(it: _Text) -> bool:
    """Apply the band as text insets (and the anchor). The shape's geometry is never changed."""
    body = _body_pr(it.element)
    if body is None:
        return False
    t_ins = it.ti + max(0, it.top - it.box_top)
    b_ins = it.bi + max(0, it.box_bottom - it.bottom) if it.bottom < it.box_bottom else it.bi
    changed = False
    if t_ins != it.ti:
        body.set("tIns", str(t_ins))
        changed = True
    if b_ins != it.bi:
        body.set("bIns", str(b_ins))
        changed = True
    return changed


def resolve_text_layout(sld, slide, slide_profile, text_fills, fits: dict[int, FitResult], refit,
                        kept_ids: set[int], position: int) -> tuple[dict[int, FitResult], dict[int, tuple[int, int]]]:
    """Give every visible text on the slide its own space (see the module docstring). `fits` comes from
    engine._plan_fits; `refit(text_fills, shape_by_id, position)` is that same function, used to fit texts
    again into reduced bands. Returns (final fits, paragraph breaks for apply_paragraph_breaks()); the slide
    XML gets the matching text insets."""
    if not text_fills:
        return fits, {}
    gap = _gap_emu()
    fills = {tf.shape_id: tf for tf in text_fills}
    items = _collect(sld, slide, slide_profile, text_fills, kept_ids)
    if len(items) < 2:
        return fits, {}
    shape_by_id = {s.shape_id: s for s in slide_profile.shapes}
    notes: list[str] = []
    capped: set[int] = set()
    for _ in range(MAX_ROUNDS):
        _measure(items, fills, fits)
        changed = False
        for it in items:
            label = _find_hole(it, items, gap)
            if label is not None:
                o0, o1 = label.content()
                it.hole, it.hole_id, changed = (o0 - gap, o1 + gap), label.shape.shape_id, True
                notes.append(f"#{it.shape.shape_id} flows around #{label.shape.shape_id}")
        if changed:
            _measure(items, fills, fits)
        order = sorted(items, key=lambda it: it.content())    # by where the text starts
        for i, up in enumerate(order):
            for low in order[i + 1:]:
                if up.hole_id == low.shape.shape_id or low.hole_id == up.shape.shape_id:
                    continue
                if (up.adjustable or low.adjustable) and _same_column(up, low):
                    did, why = _resolve_pair(up, low, gap)
                    changed |= did
                    notes += why
        over = {it.shape.shape_id for it in items if it.adjustable and it.need > it.room}
        if over - capped or (changed and over):
            capped |= over
            fits = refit(text_fills, {**shape_by_id, **{it.shape.shape_id: _capped(it) for it in items
                                                         if it.shape.shape_id in capped}}, position)
            continue
        if not changed:
            break
    _measure(items, fills, fits)
    order = sorted(items, key=lambda it: it.content())
    left = [(u.shape.shape_id, low.shape.shape_id) for i, u in enumerate(order) for low in order[i + 1:]
            if (u.adjustable or low.adjustable) and _same_column(u, low) and u.content()[1] + gap > low.content()[0]
            and u.hole_id != low.shape.shape_id and low.hole_id != u.shape.shape_id]
    written = [it.shape.shape_id for it in items if it.adjustable and _write(it)]
    if written:
        log.info("Pos %d: text kept apart inside its own boxes %s (no shape moved): %s", position, written,
                 "; ".join(dict.fromkeys(notes)))
    if left:
        log.warning("Pos %d: text pairs still closer than %.0fpt: %s", position, gap / EMU_PER_PT, left)
    breaks = {it.shape.shape_id: (it.split[0], it.split[1]) for it in items if it.split is not None}
    return fits, breaks


def apply_paragraph_breaks(sld, breaks: dict[int, tuple[int, int]]) -> None:
    """After filling: give the first paragraph below a label the space-before that starts it under the label."""
    from deckgen.engine import _shape_element      # local import: engine imports this module

    for shape_id, (index, before) in breaks.items():
        element = _shape_element(sld, shape_id)
        paras = element.findall("p:txBody/a:p", NS) if element is not None else []
        if index >= len(paras):
            continue
        p = paras[index]
        ppr = p.find("a:pPr", NS)
        if ppr is None:
            ppr = etree.Element(f"{A}pPr")
            p.insert(0, ppr)
        old = ppr.find("a:spcBef", NS)
        if old is not None:
            ppr.remove(old)
        spc = etree.Element(f"{A}spcBef")
        etree.SubElement(spc, f"{A}spcPts", val=str(max(0, min(158400, round(before / EMU_PER_PT * 100)))))
        ln = ppr.find("a:lnSpc", NS)
        if ln is not None:
            ln.addnext(spc)
        else:
            ppr.insert(0, spc)
