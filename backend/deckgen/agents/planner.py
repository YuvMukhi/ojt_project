"""Step 3: PPTX generator agent -> Slide Plan JSON.

Two agents:
  * deck-planner : slide count, sequence, layout selection and slide reuse (sees the compact catalog)
  * slot-mapper  : per planned slide, exact text/table/chart values per shape id (sees the full slide spec)
"""

import json
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from deckgen.agents.base import AgentSpec, AzureAgents
from deckgen.catalog import (catalog, fill_spec, is_cover_editable, is_image_placeholder, is_section_separator,
                             usable_slides)
from deckgen.log import get_logger
from deckgen.sections import title_overlap
from deckgen.schemas import (ContentDeck, ContentItem, ContentSlide, ContentTable, DeckSequence, ParaFill, PlannedSlide, SequenceEntry, SlideFill, SlidePlan, SlideProfile, TableFill, TemplateProfile, TextFill)

log = get_logger(__name__)

PLANNER_INSTRUCTIONS = """
You are the art director assembling a presentation from a company template library.

You receive the CONTENT (slides in narrative order, with candidate designs) and the TEMPLATE CATALOG
(available designs with item counts, slot budgets, background and purpose), plus the template's
MASTER/LAYOUT TEXT (footer, presentation title, copyright fields that appear on every slide).

Decide the final deck:
  - Slide count and order follow the content storyline. Every content slide appears exactly once
    (content_slide_order = its `order`). Use content_slide_order null only for purely structural slides.
  - For each position choose the template_slide_index whose design best fits that content:
      * item_count must equal the number of content items (or the design must have items_removable=true
        and more items than needed),
      * the purpose / category matches the content_shape (process -> process/sequence designs, pillars ->
        pillar designs, comparison -> comparison designs, cover -> cover, closing -> closing ...),
      * slot budgets must comfortably hold the text.
  - Symmetrical layout matching: Do NOT choose a multi-column, 2-column, or multi-card template slide if the
    content only has a single list of items, because unused columns/cards will be cleared and leave an
    awkward empty white void on one half of the slide. Match single lists to single-column/text layouts,
    and multi-column/card layouts only when content provides items for every column.
  - Every catalog entry is a real slide design. Use ONLY these template_slide_index values - never invent one;
    every output slide is a copy of one of these slides with the data inserted.
  - Entries with "source": "constant_slide" come from the company's constant design library. They are already
    restyled to this template's fonts, sizes, layouts and footer, so they look like the template's own slides.
    They are a FALLBACK ONLY: always use the user's own "source": "template_slide" entries first. Choose a
    constant_slide entry for a slide only when NO template_slide entry can carry that slide's content (none
    matches its content_shape / item_count / table / chart), or when every template_slide that can carry it
    was already used within the last 2 positions. Never pick a constant_slide just because it is unused or
    looks slightly better; among the fitting template_slide entries, prefer the lowest uses_so_far.
  - VARIETY: designs MAY be reused (long decks have more slides than the template has designs), but NEVER
    put the same template_slide_index - or two designs that look alike (same layout and same category) - on
    consecutive positions. Inside a section, rotate through the different designs that fit; when several
    fit a slide, prefer the one with the lowest uses_so_far, so the deck cycles through ALL the template's
    designs (design A, B, C, then A again is fine). (Code enforces this and rotates over-used designs.)
  - Every content slide with intent=section (a section divider) MUST be placed, immediately before the
    first content slide of its section, on a catalog entry with "section_divider_design": true. Cycle
    through the divider designs when there are several. Never use a "section_divider_design": true entry
    for any other slide. (Code enforces all of this.)
  - Keep a deliberate dark/light rhythm: dark for cover, section dividers and closing; mostly light for content.
  - First slide is the cover: the catalog entry marked "cover_design": true (the user's own first template
    slide) MUST be position 1 and is never used at any other position.
  - The contents / agenda / index content slide (intent=agenda) is ALWAYS position 2, right after the cover,
    on the template's own contents / agenda / index design (usually template slide 2). Never put it on an
    ordinary content design, and never use that design for any other slide. (Code enforces this.)
  - Do NOT plan a closing / thank-you slide: the template's own last slide is appended unchanged after your
    last position by code. Your last position is the last content slide.
  - Every content slide is placed on a design that can actually hold its content (a slide with items needs a
    design with body / item slots - never a title-only design without a body area). A slide must never end
    up showing only a title.
  - Do not add structural slides without content (content_slide_order null) - they render as blank slides.
  - Keep design choices meaningful: similar content types get similar design families, but alternate between
    the suitable designs so neighbouring slides look different.
  - positions start at 1 and are consecutive.
master_fills: set the presentation-title field(s) to the deck title (and the copyright/footer field if the
template asks for it to be replaced). Only include master/layout shapes whose text must change; use the exact
part and shape_id given.
uncovered_key_message_ids: key messages from the content that no slide covers (should be empty).
""".strip()


MAPPER_INSTRUCTIONS = """
You fill ONE slide of a company template with given content, shape by shape, preserving the design.

You receive the SLIDE SPEC (every shape: id, class, role, item_index, current text, paragraph styles,
capacity) and the CONTENT for this slide, plus deck context.

Rules:
  - Fill EVERY shape with cls "content" (text_fills, table_fills or chart_fills). Never fill shapes with
    cls ordinal, fixed, master_field or decorative.
  - If this is the deck's cover/title slide (position 1): fill ONLY the title and subtitle shapes.
    Every other shape on the cover slide must be left exactly as in the template - do not fill,
    reword or remove anything else, and do not request any item removal.
    If the prompt says "COVER MODE: stand-in", the template had no cover and this slide is a repurposed
    design: still fill ONLY title and subtitle (title = deck title, subtitle = short descriptor, or the
    date/author line if the design has no subtitle shape); all its other text is cleared automatically.
  - If the SLIDE SPEC marks "section_separator": true: fill ONLY the title (or the single most
    prominent content text shape) with a short section name (3-6 words, must fit on one line).
    Every other shape on this slide - in particular its background art/photo - must be left exactly
    as in the template: do not fill, reword or remove anything else, and do not request any table,
    chart fill or item removal. This preserves the design's visual impact.
  - If the CONTENT has intent "agenda" (the contents / index page): write the section names, in their serial
    order, into the slide's agenda entries (one section per entry, entry 0 = first section), each exactly as
    given. Keep the template's numbering / ordinal shapes; do not add descriptions the content does not give.
  - Map content items to the slide's items by item_index (item 0 = first content item, in reading order).
    If the slide has icons (icon_meanings), you may reorder content items so each item matches its icon.
  - A shape's text is a list of paragraphs. For each paragraph choose style_ref = the index of the existing
    paragraph whose formatting it must copy (e.g. bold heading paragraph vs bullet paragraph inside the same
    text box). Keep the original structure: if the template shape has a heading paragraph followed by bullets,
    produce a heading paragraph followed by bullet paragraphs.
  - Respect capacity HARD limits: total characters of a shape <= max_chars_total, lines <= max_lines,
    single_line shapes must fit on one line (<= chars_per_line). Aim for 70-95% of chars_in_template when it
    is within the budget, so the design looks as intended. Shorten wording rather than exceed.
  - Multi-column / card designs: keep the text of sibling items (same role, different item_index) of
    similar length so the columns look balanced; the narrower the column, the shorter the text. The engine
    shrinks text that does not fit and, as a last resort, cuts it - so writing within capacity keeps your wording.
  - Never put bullet characters or numbering into the text; formatting comes from style_ref.
  - Tables: rows include the header row first; every row must have exactly the table's column count.
  - Charts: give categories and one or more numeric series.
  - remove_shape_ids: only if items_removable is true and the content has fewer items than the slide;
    list ALL shape ids of the unused items (the last items in reading order).
  - Image / photo placeholders (shapes whose text is an instruction such as "Photo", "Replace with image",
    "Client specific image to be used", "Insert logo") are never filled with text; they are not cls content.
  - Keep ALL the content for this slide: every item and bullet must appear. Prefer concise rewording over
    dropping a point; never leave a content shape that has matching content empty.
  - Use only the given content; do not invent facts or numbers.
  - speaker_notes: 2-4 sentences for the presenter, from the content.
  - mapping_notes: one line explaining notable choices.
""".strip()


def planner_spec() -> AgentSpec:
    return AgentSpec(key="deck-planner", instructions=PLANNER_INSTRUCTIONS, output_model=DeckSequence)


def mapper_spec() -> AgentSpec:
    return AgentSpec(key="slot-mapper", instructions=MAPPER_INSTRUCTIONS, output_model=SlideFill)


# ----------------------------------------------------------------------
# Deterministic validation of agent output
# ----------------------------------------------------------------------

def _enforce_cover(kept: list[SequenceEntry], profile: TemplateProfile, content: ContentDeck) -> list[SequenceEntry]:
    """Whenever a cover design is known (the template's own cover, or the auto-selected stand-in), it is
    ALWAYS position 1, carries the cover content slide (deck title/subtitle) and is used nowhere else.
    The planner is not trusted with this: a template that has a cover must produce a deck that opens on it."""
    if profile.cover_slide_index is None:
        return kept
    cover_order = next((c.order for c in content.slides if c.intent == "cover"), None)
    rest = [e for e in kept
            if e.template_slide_index != profile.cover_slide_index
            and (cover_order is None or e.content_slide_order != cover_order)]
    dropped = len(kept) - len(rest) - (1 if kept and kept[0].template_slide_index == profile.cover_slide_index else 0)
    if dropped > 0:
        log.warning("Planner used the cover design / cover content elsewhere %d time(s) -> moved to position 1",
                    dropped)
    kind = "Stand-in" if profile.cover_inferred else "Template"
    cover = SequenceEntry(position=0, template_slide_index=profile.cover_slide_index,
                          content_slide_order=cover_order,
                          rationale=f"{kind} cover design is always the title page (position 1).")
    log.info("%s cover: template slide %d placed at position 1", kind, profile.cover_slide_index)
    return [cover] + rest


# ----------------------------------------------------------------------
# Contents / agenda / index page: always the input template's own contents slide, right after the cover
# ----------------------------------------------------------------------

_AGENDA_TITLE = re.compile(r"^\s*(contents?|agenda|index|table of contents)\s*:?\s*$", re.IGNORECASE)


def _agenda_designs(profile: TemplateProfile) -> list[int]:
    """The input template's own contents / agenda / index slide(s): first by the analyst's category, else by a
    slide whose own text says 'Contents' / 'Agenda' / 'Index'. Closest to template slide 2 first (that is
    where it usually sits)."""
    special = {profile.cover_slide_index, profile.closing_slide_index, *profile.section_slide_indices}
    pool = [s for s in _template_designs(profile) if s.index not in special]
    found = [s.index for s in pool if _AGENDA_CAT.search(s.analysis.category or "")]
    if not found:
        found = [s.index for s in pool if any(_AGENDA_TITLE.match(sh.text or "") for sh in s.shapes)]
    return sorted(found, key=lambda i: (abs(i - 2), i))


def _section_names(content: ContentDeck) -> list[str]:
    """Section headings in their serial (storyline) order - exactly as the section cover slides show them."""
    return [c.title.strip() for c in sorted(content.slides, key=lambda c: c.order)
            if c.intent == "section" and (c.title or "").strip()]


def _agenda_content(cs: ContentSlide, slide: SlideProfile, content: ContentDeck) -> ContentSlide:
    """The contents page content = the section headings in serial order (table rows when the template's
    contents slide is a table, else one item per section). Without sections the writer's own entries stay."""
    names = _section_names(content)
    if not names:
        return cs
    if any(s.table for s in slide.shapes if s.cls == "content"):
        return cs.model_copy(update={"items": [], "table": ContentTable(headers=[], rows=[[n] for n in names]),
                                     "content_shape": "list"})
    proto = next((i for c in content.slides for i in c.items), None)
    items = [proto.model_copy(update={"heading": n, "body": "", "bullets": []}) if proto is not None
             else ContentItem(heading=n, body="", bullets=[], source_refs=[]) for n in names]
    return cs.model_copy(update={"items": items, "table": None, "content_shape": "list"})


def _enforce_agenda(kept: list[SequenceEntry], profile: TemplateProfile, content: ContentDeck) -> list[SequenceEntry]:
    """The contents / agenda / index page is ALWAYS the input template's own contents slide (usually slide 2),
    placed at position 2 right after the cover, carrying the section headings in serial order; that slide is
    used for nothing else. The planner is not trusted with this: the contents slide's entry count rarely
    'fits' the content, so it used to be moved to an ordinary content page."""
    agenda_cs = next((c for c in sorted(content.slides, key=lambda c: c.order) if c.intent == "agenda"), None)
    designs = _agenda_designs(profile)
    if agenda_cs is None and designs and _section_names(content):
        # the writer made no contents page but the template has one: add it (the section list)
        # copied from an existing slide (so every schema field is valid), with an order below every other
        # slide: no section or later slide ever counts it as one of its own
        base = min(content.slides, key=lambda c: c.order)
        agenda_cs = base.model_copy(update={
            "order": base.order - 1, "intent": "agenda", "content_shape": "list", "title": "Contents",
            "subtitle": None, "items": [], "table": None, "chart": None, "key_message_ids": [],
            "candidate_template_slides": [], "speaker_notes": ""})
        content.slides.append(agenda_cs)
        log.info("No contents page in the content -> one is added from the section headings")
    if agenda_cs is None or not designs:
        if agenda_cs is not None:
            log.warning("Content has a contents page but the template has no contents/agenda/index slide "
                        "-> planner's choice kept")
        return kept
    by_index = {s.index: s for s in profile.slides}
    for d in designs:                                  # found by its text only: mark it so no other slide uses it
        if not _AGENDA_CAT.search(by_index[d].analysis.category or ""):
            by_index[d].analysis.category = f"contents ({by_index[d].analysis.category or 'agenda'})"
    planned = next((e.template_slide_index for e in kept if e.content_slide_order == agenda_cs.order), None)
    design = planned if planned in designs else designs[0]
    rest = [e for e in kept if e.content_slide_order != agenda_cs.order and e.template_slide_index not in designs]
    at = 1 if rest and rest[0].template_slide_index == profile.cover_slide_index else 0
    rest.insert(at, SequenceEntry(position=0, template_slide_index=design, content_slide_order=agenda_cs.order,
                                  rationale="Template's own contents/agenda slide, always right after the cover."))
    i = next(k for k, c in enumerate(content.slides) if c.order == agenda_cs.order)
    content.slides[i] = _agenda_content(agenda_cs, by_index[design], content)
    log.info("Contents page: template slide %d at position %d with %d section heading(s) (planner had %s)",
             design, at + 1, len(_section_names(content)), planned)
    return rest


# ----------------------------------------------------------------------
# Blank-slide safety: which designs can always show a slide's content
# ----------------------------------------------------------------------

def _title_shape(slide: SlideProfile):
    return next((s for s in slide.shapes if s.cls == "content" and s.paragraphs and not is_image_placeholder(s)
                 and (s.role == "title" or s.placeholder_type in ("TITLE", "CENTER_TITLE"))), None)


def _body_capable(slide: SlideProfile) -> list:
    """Content text boxes (not the title, not an image placeholder) that wrap over several lines: the
    deterministic fallback can always write a slide's items into the largest one."""
    title = _title_shape(slide)
    return [s for s in slide.shapes if s.cls == "content" and s.paragraphs and s is not title
            and s.role != "title" and not is_image_placeholder(s)
            and s.capacity is not None and not s.capacity.single_line and s.capacity.max_chars >= 80]


def _needs_body(cs: ContentSlide | None) -> bool:
    return cs is not None and cs.intent not in ("cover", "section") and bool(
        cs.items or (cs.subtitle or "").strip() or cs.table is not None or cs.chart is not None)


def _safe_for(slide: SlideProfile, cs: ContentSlide | None) -> bool:
    """A design is safe for a slide when, whatever the slot mapper does, the slide cannot end up blank: it
    has a body text box the fallback fill can use (tables / charts: the design's own table / chart)."""
    if not _needs_body(cs):
        return True
    fillable = [s for s in slide.shapes if s.cls == "content"]
    if cs.table is not None and any(s.table for s in fillable):
        return True
    if cs.chart is not None and any(s.chart for s in fillable):
        return True
    return bool(_body_capable(slide))


def _is_constant(slide: SlideProfile | None) -> bool:
    """A design merged in from the constant template (constant_library), not one of the user's own slides."""
    return slide is not None and bool(slide.source_file)


# Constant designs are a fallback: the order in which (tier, is constant) candidate groups are tried. A constant
# design is drawn only when no template design that suits the content (tier 0) keeps the gap, and before the
# template's own weaker structural / plain-list fits (tiers 1-2).
_DRAW_ORDER = ((0, False), (0, True), (1, False), (2, False), (1, True), (2, True))


def _draw_rank(c: tuple) -> int:
    return _DRAW_ORDER.index((c[1], _is_constant(c[0])))


def _template_designs(profile: TemplateProfile) -> list[SlideProfile]:
    """Designs a generated deck may use: ONLY real slides of the input template. Bare slideLayout 'fallback'
    designs are never used - every output slide is a copy of an input template slide with the data inserted."""
    return [s for s in usable_slides(profile) if not s.is_synthetic_layout]


def _similar(a: SlideProfile | None, b: SlideProfile | None) -> bool:
    """Two designs 'look the same' when they are the same design, or sit on the same slide layout AND serve
    the same kind of slide (category) - e.g. two text-list designs on one 'Title & subtitle' layout."""
    if a is None or b is None:
        return False
    if a.index == b.index:
        return True
    cat_a, cat_b = (a.analysis.category or "").strip().lower(), (b.analysis.category or "").strip().lower()
    layout_a, layout_b = getattr(a, "layout_part", ""), getattr(b, "layout_part", "")
    return bool(cat_a) and bool(layout_a) and layout_a == layout_b and cat_a == cat_b


def _safe_design(cs: ContentSlide | None, profile: TemplateProfile, avoid: set,
                 exclude: set | None = None) -> int | None:
    """The most dependable design for a slide that would otherwise be blank: for a divider another divider
    design with a known title box; for content a general title + body design (largest body first), never the
    cover / closing / divider / contents designs. Order: designs in `exclude` (one that already went blank)
    last, then general text designs before specialised ones (CV, case study...), then designs that neither
    are nor look like the neighbours (`avoid`), roomiest body first. Only real template slides are used."""
    exclude = exclude or set()
    if cs is not None and cs.intent == "section":
        dividers = [d for d in profile.section_slide_indices if d in profile.section_title_shape_ids]
        if dividers:
            return sorted(dividers, key=lambda d: (d in exclude, d in avoid))[0]
    by_index = {s.index: s for s in profile.slides}
    near = [by_index.get(a) for a in avoid if a is not None]
    special = {profile.cover_slide_index, profile.closing_slide_index, *profile.section_slide_indices}
    pool = [s for s in _template_designs(profile)
            if s.index not in special and _title_shape(s) is not None and _body_capable(s)
            and not _AGENDA_CAT.search(s.analysis.category or "")
            and not re.search(r"\bcover\b|title (slide|page)", s.analysis.category or "", re.IGNORECASE)
            and not any(x.table or x.chart for x in s.shapes if x.cls == "content")]
    if not pool:
        return None
    pool.sort(key=lambda s: (s.index in exclude, not _is_generic(s), s.index in avoid,
                             any(_similar(s, n) for n in near),
                             -max(x.capacity.max_chars for x in _body_capable(s))))
    return pool[0].index


# ----------------------------------------------------------------------
# Variety: content-aware, weighted random design choice over the whole deck
# ----------------------------------------------------------------------

VARIETY_WINDOW = 3          # a design seen within the last N slides is strongly discouraged (no A-B-A-B rhythm)
_WORD = re.compile(r"[a-z]{4,}")
_NOISE = {"slide", "slides", "design", "text", "list", "with", "title", "subtitle", "content", "body", "bullet",
          "detailed", "layout", "fallback", "page", "template", "only", "other", "full", "width", "area"}


def _min_gap() -> int:
    """DECK_MIN_GAP: a design may come back only after this many slides (3 = at least two OTHER slides in
    between: A B C A is fine, A B A is not). 2 = only back-to-back is forbidden."""
    try:
        return max(2, int(os.environ.get("DECK_MIN_GAP") or 3))
    except ValueError:
        return 3

def _candidates(cs: ContentSlide, planned: SlideProfile | None, usable: list[SlideProfile]) -> list[tuple]:
    """Every real template design that can safely carry `cs`, as (design, tier, score):
      tier 0 - fits the content and suits it (the normal choice: planner's pick, writer's candidates, general
               text designs, designs made for this kind of content);
      tier 1 - fits the content's structure (same item count / removable items) but was not made for it;
      tier 2 - a general title + body design that shows the items as a plain list.
    Tiers 1 and 2 are used only when tier 0 cannot keep the same design apart (DECK_MIN_GAP): templates that
    have just one or two text designs otherwise force A-B-A-B or A-A-A."""
    relax = cs.intent in ("content", "summary")
    plain = _as_text_slide(cs) if relax and cs.table is None and cs.chart is None else None
    out = []
    for s in usable:
        if _design_fits(s, cs) and _safe_for(s, cs):
            score = _suitability(s, cs, planned)
            if score > 0:
                out.append((s, 0, score))
            elif relax:
                out.append((s, 1, 0.25 * _volume_fit(s, cs)))
        elif plain is not None and _is_generic(s) and _design_fits(s, plain) and _safe_for(s, plain):
            out.append((s, 2, 0.2 * _volume_fit(s, plain)))
    return out


def _rng() -> random.Random:
    """Controlled randomness for design choice. DECK_RANDOM_SEED=<int> fixes the seed (same inputs -> same
    deck); unset, every run draws a fresh seed, so repeated runs give a different but always valid mix of
    designs. The seed is logged so any deck can be reproduced."""
    seed = (os.environ.get("DECK_RANDOM_SEED") or "").strip()
    value = int(seed) if seed.lstrip("-").isdigit() else random.SystemRandom().randrange(1, 2 ** 31)
    log.info("Design variety seed %d (set DECK_RANDOM_SEED=%d to reproduce this deck)", value, value)
    return random.Random(value)


def _design_fits(slide: SlideProfile, cs: ContentSlide | None) -> bool:
    """Can `slide` (a template design) carry content slide `cs` without losing content or leaving
    visibly empty slots? Conservative on purpose: a swap must never make a slide worse."""
    fillable = [s for s in slide.shapes if s.cls == "content"]
    has_table = any(s.table for s in fillable)
    has_chart = any(s.chart for s in fillable)
    separator = is_section_separator(slide)
    a = slide.analysis
    if cs is None:                                    # structural slide without content
        return not has_table and not has_chart and not separator
    if (cs.table is not None) != has_table or (cs.chart is not None) != has_chart:
        return False
    if cs.intent == "section":
        return separator or (a.item_count == 0 and len(fillable) <= 3)
    if separator or (cs.intent in ("cover", "closing") and cs.intent not in a.category.lower()):
        return False
    if cs.intent != "cover" and re.search(r"\bcover\b|title (slide|page)", a.category, re.IGNORECASE):
        return False                                  # a cover-style design (e.g. an optional 2nd cover) is no content page
    if cs.intent != "agenda" and _AGENDA_CAT.search(a.category or ""):
        return False                                  # contents / agenda designs only carry the contents page
    if cs.intent == "agenda" and "agenda" not in a.category.lower() and "content" not in a.category.lower():
        return False
    n = len(cs.items)
    if n == 0:
        return a.item_count == 0 or a.items_removable
    if a.item_count == n or (a.items_removable and a.item_count >= n):
        return True
    # plain text/list designs (no repeating items) take any number of items as paragraphs/bullets
    return a.item_count == 0 and cs.content_shape in ("text", "list", "other") and any(
        s.role in ("body", "bullets") for s in fillable)


_AGENDA_CAT = re.compile(r"agenda|contents|table of content|\bindex\b", re.IGNORECASE)
_GENERIC_CAT = re.compile(r"\btext\b|\blist\b|bullet|content|title only|title & subtitle|layout-fallback|body",
                          re.IGNORECASE)


def _is_generic(slide: SlideProfile) -> bool:
    """A general-purpose text design (title + body). Specialised designs (team CVs, case studies, KPIs,
    processes, ...) are only used where the content itself asks for them."""
    return any(s.generated for s in slide.shapes) or bool(_GENERIC_CAT.search(slide.analysis.category or ""))


def _as_text_slide(cs: ContentSlide) -> ContentSlide:
    return cs.model_copy(update={"intent": "content", "content_shape": "list"})


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in _WORD.findall((text or "").lower())} - {w.rstrip("s") for w in _NOISE}


def _topic_match(slide: SlideProfile, cs: ContentSlide) -> bool:
    """The design was made for this kind of content (its category / best-for words appear in the slide's title
    or content shape), e.g. a 'process' design for a process, a 'case study' design for a case study."""
    a = slide.analysis
    return bool((_words(a.category) | _words(" ".join(a.best_for)))
                & _words(f"{cs.title or ''} {cs.subtitle or ''} {cs.content_shape}"))


def _volume_fit(slide: SlideProfile, cs: ContentSlide) -> float:
    """How well the amount of text suits the design's room: overfull designs (text would shrink or be split)
    and near-empty designs (a few words on a large canvas) are less likely to be picked."""
    need = len(cs.subtitle or "") + sum(len(i.heading) + len(i.body) + sum(len(b) for b in i.bullets)
                                        for i in cs.items)
    room = sum(s.capacity.max_chars for s in slide.shapes
               if s.cls == "content" and s.role != "title" and s.capacity is not None)
    if not need or not room:
        return 1.0
    ratio = need / room
    return 0.3 if ratio > 1.0 else 0.6 if ratio < 0.12 else 1.0


def _suitability(s: SlideProfile, cs: ContentSlide, planned: SlideProfile | None) -> float:
    """Content fit of design `s` for `cs` (0 = not a sensible choice). The planner's own pick and the writer's
    candidates score highest; general text designs are interchangeable with each other; a specialised design
    (CV, case study, process, ...) is only offered when it was chosen for, or matches, this content."""
    planned_special = planned is not None and not _is_generic(planned) and _design_fits(planned, cs)
    if planned is not None and s.index == planned.index:
        score = 3.0
    elif s.index in cs.candidate_template_slides or (_topic_match(s, cs) and not _is_generic(s)):
        score = 2.0
    elif planned is not None and s.analysis.category.lower() == planned.analysis.category.lower() and (
            _is_generic(planned) or planned.index in cs.candidate_template_slides or _topic_match(planned, cs)):
        score = 1.5                                  # same design family as a pick that suits this content
    elif _is_generic(s):
        score = 0.3 if planned_special else 1.0      # never trade a fitting specialised design for plain text lightly
    else:
        return 0.0
    if s.is_synthetic_layout:
        score *= 0.4                                 # proven template designs before blank layouts
    return score * _volume_fit(s, cs)


def _variety_mode() -> str:
    """DECK_VARIETY=planner (default): the template agent's (deck planner's) design choice wins; code only
    replaces a pick that repeats the previous slide or cannot safely carry the content. DECK_VARIETY=spread:
    every content slide is re-drawn by weighted random choice for maximum variety."""
    mode = (os.environ.get("DECK_VARIETY") or "planner").strip().lower()
    return mode if mode in ("planner", "spread") else "planner"


def _diversify_designs(kept: list[SequenceEntry], profile: TemplateProfile, content: ContentDeck,
                       rng: random.Random) -> list[SequenceEntry]:
    """Design variety without ever risking a blank slide - using ONLY real template slides.

    Hard rule (whenever the template allows it): the same design comes back only after DECK_MIN_GAP slides
    (default 3, i.e. at least two different slides in between). Soft rules: no look-alike (_similar) next to
    each other, least-used designs most likely (weight / (1 + uses)^2), weighted random among equals.

    1. Candidates per slide (_candidates): suitable designs first (tier 0), then structurally fitting ones
       (tier 1), then plain title + body designs showing the items as a list (tier 2).
    2. Left to right: the planner's pick is kept (DECK_VARIETY=planner, default) when it is tier 0, keeps the
       gap, is not over-used and does not look like the previous slide; otherwise a design is drawn from the
       lowest tier that keeps the gap, avoiding designs that a following slide within the gap needs as its
       only option (look-ahead). Constant-template designs are a fallback (_DRAW_ORDER): one is kept or drawn
       only when no template design that suits the content keeps the gap.
    3. Repair: any remaining too-close pair is re-tried by changing either slide.
    Fixed slides (cover, section dividers, closing, slides without content) are never changed."""
    mode = _variety_mode()
    gap = _min_gap()
    by_index = {s.index: s for s in profile.slides}
    special = {profile.cover_slide_index, profile.closing_slide_index, *profile.section_slide_indices}
    usable = [s for s in _template_designs(profile) if s.index not in special]
    n = len(kept)
    original = [e.template_slide_index for e in kept]
    seq = list(original)
    cands: list[list[tuple] | None] = []
    for i, entry in enumerate(kept):
        cs = _content_for(entry.content_slide_order, content)
        fixed = (i == 0 and entry.template_slide_index == profile.cover_slide_index) or cs is None \
            or cs.intent in ("section", "agenda") or entry.template_slide_index == profile.closing_slide_index
        c = None if fixed else _candidates(cs, by_index.get(entry.template_slide_index), usable)
        cands.append(c or None)                      # no candidate at all -> the planner's design stays

    def too_close(i: int, design: int, upto: int | None = None) -> bool:
        lo, hi = max(0, i - gap + 1), min(n, i + gap) if upto is None else upto
        return any(seq[k] == design for k in range(lo, hi) if k != i)

    def weight(i: int, s: SlideProfile, score: float, uses: dict) -> float:
        bonus = 1.5 if s.index == original[i] else 1.0
        return score * bonus / (1 + uses.get(s.index, 0)) ** 2

    # 2. left to right
    uses: dict[int, int] = {}
    for i in range(n):
        if cands[i] is not None:
            prev = by_index.get(seq[i - 1]) if i else None
            reserved = set()
            for k in range(i + 1, min(n, i + gap)):  # look-ahead: a later slide's only tier-0 option
                if cands[k] is not None:
                    only = {s.index for s, t, _ in cands[k] if t == 0}
                    if len(only) == 1:
                        reserved |= only
            planned = by_index.get(original[i])
            tier0 = {s.index for s, t, _ in cands[i] if t == 0}
            # a template design is not rotated out just because a constant design is still unused
            peers = [s for s, t, _ in cands[i] if t == 0 and (_is_constant(planned) or not _is_constant(s))]
            least = min((uses.get(s.index, 0) for s in peers), default=0)
            overused = uses.get(original[i], 0) > least + 1
            # a constant pick gives way whenever a free template design suits the content (constants are a fallback)
            outfitted = _is_constant(planned) and any(
                t == 0 and not _is_constant(s) and s.index not in reserved and not too_close(i, s.index, upto=i)
                and not _similar(s, prev) for s, t, _ in cands[i])
            keep = mode == "planner" and original[i] in tier0 and not overused and original[i] not in reserved \
                and not too_close(i, original[i], upto=i) and not _similar(planned, prev) and not outfitted
            if not keep:
                choice = None
                ok = [c for c in cands[i] if not too_close(i, c[0].index, upto=i)]
                for pool in ([c for c in ok if c[0].index not in reserved], ok):
                    for tier, constant in _DRAW_ORDER:
                        group = [c for c in pool if c[1] == tier and _is_constant(c[0]) == constant]
                        group = [c for c in group if not _similar(c[0], prev)] or group
                        if group:
                            choice = rng.choices([c[0] for c in group],
                                                 weights=[weight(i, s, sc, uses) for s, _, sc in group], k=1)[0]
                            break
                    if choice is not None:
                        break
                if choice is None:                   # nothing keeps the gap: the furthest-back design
                    def distance(c: tuple) -> int:
                        return next((i - k for k in range(i - 1, -1, -1) if seq[k] == c[0].index), n)
                    best = max(distance(c) for c in cands[i])
                    group = [c for c in cands[i] if distance(c) == best]
                    choice = rng.choices([c[0] for c in group],
                                         weights=[weight(i, s, sc, uses) for s, _, sc in group], k=1)[0]
                seq[i] = choice.index
        uses[seq[i]] = uses.get(seq[i], 0) + 1

    # 3. repair: change either slide of a too-close pair to a design that keeps the gap on both sides
    for _ in range(3):
        fixed_any = False
        for i in range(n):
            if not too_close(i, seq[i]):
                continue
            partners = [k for k in range(max(0, i - gap + 1), min(n, i + gap)) if k != i and seq[k] == seq[i]]
            for x in [i] + partners:
                if cands[x] is None:
                    continue
                prev = by_index.get(seq[x - 1]) if x else None
                options = sorted((c for c in cands[x] if c[0].index != seq[x] and not too_close(x, c[0].index)),
                                 key=lambda c: (_draw_rank(c), _similar(c[0], prev), -c[2]))
                if options:
                    seq[x] = options[0][0].index
                    fixed_any = True
                    break
        if not fixed_any:
            break

    # apply + log
    changed, close = 0, []
    tier_of = lambda i: next((t for s, t, _ in (cands[i] or []) if s.index == seq[i]), None)   # noqa: E731
    for i, entry in enumerate(kept):
        if seq[i] != original[i]:
            changed += 1
            tier = tier_of(i)
            why = {0: "variety", 1: "variety (structural fit)", 2: "variety (shown as a plain list)"}.get(tier,
                                                                                                       "variety")
            log.info("Pos %d: design %d -> %d ('%s') for %s", i + 1, original[i], seq[i],
                     by_index[seq[i]].analysis.category, why)
            entry.rationale = (entry.rationale + " | " if entry.rationale else "") + \
                f"design {seq[i]} chosen for {why} (same design kept {gap - 1}+ slides apart)"
            entry.template_slide_index = seq[i]
        if too_close(i, seq[i], upto=i):
            close.append(i + 1)
    for pos in close:
        i = pos - 1
        log.warning("Pos %d: design %d is used again within %d slides - no other template design can carry this "
                    "content (%d candidate(s): %s)", pos, seq[i], gap - 1, len(cands[i] or []),
                    sorted({s.index for s, _, _ in (cands[i] or [])}))
    final_uses: dict[int, int] = {}
    for d in seq:
        final_uses[d] = final_uses.get(d, 0) + 1
    log.info("Design variety (%s mode, min gap %d): %d slide(s) re-chosen; %d too close; %d distinct designs over "
             "%d slides; uses %s", mode, gap, changed, len(close), len(set(seq)), n, dict(sorted(final_uses.items())))
    return kept


# ----------------------------------------------------------------------
# Section dividers: compulsory, in front of every section, on a template divider design
# ----------------------------------------------------------------------

def _enforce_sections(kept: list[SequenceEntry], profile: TemplateProfile,
                      content: ContentDeck) -> list[SequenceEntry]:
    section_orders = sorted(c.order for c in content.slides if c.intent == "section")
    designs = list(profile.section_slide_indices)
    if not section_orders:
        return kept
    if not designs:
        log.error("Content has %d sections but the template offers no divider design", len(section_orders))
        return kept

    # 1. every section slide placed, right before the first slide of its section
    placed = {e.content_slide_order for e in kept}
    for order in section_orders:
        if order in placed:
            continue
        entry = SequenceEntry(position=0, template_slide_index=designs[0], content_slide_order=order,
                              rationale="Compulsory section divider (inserted by code).")
        at = next((i for i, e in enumerate(kept) if i > 0 and e.content_slide_order is not None
                   and e.content_slide_order > order), None)
        if at is None:
            last_cs = _content_for(kept[-1].content_slide_order, content) if kept else None
            at = len(kept) - 1 if len(kept) > 1 and last_cs is not None and last_cs.intent == "closing" \
                else len(kept)
        kept.insert(at, entry)
        log.warning("Section divider (content slide %d) was missing from the plan -> inserted at position %d",
                    order, at + 1)

    # a divider sits directly before the first slide of its section; a divider whose section has no content
    # stays where it is (content.json slides are never removed) and is logged / reported by deck_checks
    bounds = section_orders[1:] + [10 ** 9]
    for order, upper in zip(section_orders, bounds):
        i = next(k for k, e in enumerate(kept) if e.content_slide_order == order)
        members = [k for k, e in enumerate(kept) if k > 0 and e.content_slide_order is not None
                   and order < e.content_slide_order < upper]
        if not members:
            log.warning("Section divider (content slide %d) has no content after it -> kept", order)
            continue
        target = min(members)
        if target != i + 1:
            entry = kept.pop(i)
            kept.insert(target - 1 if target > i else target, entry)

    # 2. dividers on divider designs (rotating), divider designs only on dividers
    by_index = {s.index: s for s in profile.slides}
    uses = {d: 0 for d in designs}
    prev_divider = None
    for i, e in enumerate(kept):
        if i == 0:
            continue
        neighbours = {kept[i - 1].template_slide_index,
                      kept[i + 1].template_slide_index if i + 1 < len(kept) else None}
        if e.content_slide_order in section_orders:
            # Choose the subsection cover design: one the template made for this very section (its original
            # title matches) first, then the least-used one, never the previous divider's design.
            sec_title = (_content_for(e.content_slide_order, content).title or "")
            pool = [d for d in designs if d != prev_divider and d not in neighbours] or \
                   [d for d in designs if d != prev_divider] or designs

            def old_title(d: int) -> str:
                tid = profile.section_title_shape_ids.get(d)
                return next((s.text for s in by_index[d].shapes if s.shape_id == tid), "")

            choice = min(pool, key=lambda d: (-round(title_overlap(old_title(d), sec_title), 2) if
                                              title_overlap(old_title(d), sec_title) >= 0.5 else 0,
                                              uses[d], designs.index(d)))
            if choice != e.template_slide_index:
                log.info("Pos %d: subsection cover '%s' -> template divider design %d (was %d)", i + 1, sec_title,
                         choice, e.template_slide_index)
            e.template_slide_index = choice
            uses[e.template_slide_index] = uses.get(e.template_slide_index, 0) + 1
            prev_divider = e.template_slide_index
        elif e.template_slide_index in designs and e.template_slide_index != profile.cover_slide_index:
            cs = _content_for(e.content_slide_order, content)
            pool = [s for s in usable_slides(profile)
                    if s.index not in designs and s.index != profile.cover_slide_index
                    and s.index not in neighbours and not s.is_synthetic_layout and _design_fits(s, cs)]
            if pool:
                choice = min(pool, key=lambda s: sum(1 for x in kept if x.template_slide_index == s.index))
                log.warning("Pos %d: divider design %d used for a non-section slide -> design %d", i + 1,
                            e.template_slide_index, choice.index)
                e.template_slide_index = choice.index
    return kept


def _choose_design(cs: ContentSlide | None, profile: TemplateProfile, kept: list[SequenceEntry], at: int,
                   rng: random.Random) -> int | None:
    """A design that can carry `cs` at position `at` of `kept`: the writer's candidates first, then any fitting
    design; only real template slides; never the cover / closing designs, divider designs only for dividers,
    never the neighbours' design (and preferably not a look-alike of it); least-used preferred,
    controlled-random among equals."""
    by_index = {s.index: s for s in profile.slides}
    neighbour_ids = {kept[at - 1].template_slide_index if at > 0 else None,
                     kept[at].template_slide_index if at < len(kept) else None}
    near = [by_index.get(n) for n in neighbour_ids if n is not None]
    is_section = cs is not None and cs.intent == "section"
    uses: dict[int, int] = {}
    for e in kept:
        uses[e.template_slide_index] = uses.get(e.template_slide_index, 0) + 1
    designs = [s for s in _template_designs(profile)
               if s.index not in (profile.cover_slide_index, profile.closing_slide_index)]
    pool = [s for s in designs
            if (s.index in profile.section_slide_indices) == is_section
            and _design_fits(s, cs) and _safe_for(s, cs)]
    if not pool and cs is not None and not is_section and cs.table is None and cs.chart is None:
        # nothing matches the exact item structure: a plain body-text design carries any items as bullets
        plain = _as_text_slide(cs)
        pool = [s for s in designs
                if s.index not in profile.section_slide_indices
                and _is_generic(s) and _design_fits(s, plain) and _safe_for(s, plain)]
    if not pool:
        return None
    preferred = [s for s in pool if cs is not None and s.index in cs.candidate_template_slides]
    generic = [s for s in pool if _is_generic(s)]
    roomy = [s for s in generic if any(x.generated for x in s.shapes)]     # full-width body area: most room
    differ = lambda group: [s for s in group if not any(_similar(s, n) for n in near)]   # noqa: E731
    free = lambda group: [s for s in group if s.index not in neighbour_ids]              # noqa: E731
    # a specialised design (CV, case study...) is only a last resort for content that did not ask for it
    for group in (differ(preferred), differ(roomy), differ(generic), free(preferred), free(roomy), free(generic),
                  differ(pool), free(pool), preferred, roomy, generic, pool):
        if group:
            weights = [1.0 / (1 + uses.get(s.index, 0)) ** 2 for s in group]
            return rng.choices(group, weights=weights, k=1)[0].index
    return None


def _complete_and_fit(kept: list[SequenceEntry], profile: TemplateProfile,
                      content: ContentDeck, rng: random.Random) -> list[SequenceEntry]:
    """Root-cause guards against blank slides and lost content in the planner output:
      * entries without content (other than the cover) render as empty template designs -> dropped;
      * an entry for a content slide that does not exist, or a second entry for the same content -> dropped;
      * a content slide the planner never placed (content generated but not inserted) -> inserted in story
        order on a fitting design;
      * a content slide placed on a design that cannot carry it (e.g. bullets on a title-only design, which
        renders as a lone title over an empty page) -> moved to a design that fits."""
    by_index = {s.index: s for s in profile.slides}
    orders = {c.order for c in content.slides}
    cover_order = next((c.order for c in content.slides if c.intent == "cover"), None)
    seen: set[int] = set()
    out: list[SequenceEntry] = []
    for i, e in enumerate(kept):
        if i == 0 and e.template_slide_index == profile.cover_slide_index:
            out.append(e)
            if e.content_slide_order is not None:
                seen.add(e.content_slide_order)
            continue
        if e.content_slide_order is None:
            log.warning("Planner placed design %d without content -> dropped (would render blank)",
                        e.template_slide_index)
            continue
        if e.content_slide_order not in orders or e.content_slide_order in seen:
            log.warning("Planner entry for content slide %s is unknown or a duplicate -> dropped",
                        e.content_slide_order)
            continue
        seen.add(e.content_slide_order)
        out.append(e)

    # content slides the planner skipped are inserted in story order (cover content lives on position 1)
    for c in sorted(content.slides, key=lambda x: x.order):
        if c.order in seen or c.order == cover_order or c.intent == "section":
            continue                                   # dividers are placed by _enforce_sections
        at = next((k for k, e in enumerate(out) if k > 0 and e.content_slide_order is not None
                   and e.content_slide_order > c.order), len(out))
        design = _choose_design(c, profile, out, at, rng)
        if design is None:
            near = {out[k].template_slide_index for k in (at - 1, at) if 0 <= k < len(out)}
            design = _safe_design(c, profile, near)
        if design is None:                             # never leave a content slide out: any content design
            design = next((s.index for s in _template_designs(profile)
                           if s.index not in (profile.cover_slide_index, profile.closing_slide_index,
                                              *profile.section_slide_indices)), None)
            log.error("Content slide %d ('%s'): no template design fits it -> placed on design %s anyway",
                      c.order, c.title, design)
        if design is None:
            continue
        out.insert(at, SequenceEntry(position=0, template_slide_index=design, content_slide_order=c.order,
                                     rationale="Inserted by code: the planner did not place this content slide."))
        seen.add(c.order)
        log.warning("Content slide %d ('%s') was not placed by the planner -> inserted at position %d on design %d",
                    c.order, c.title, at + 1, design)

    # every content slide on a design that can carry it
    agenda_designs = set(_agenda_designs(profile))
    for i, e in enumerate(out):
        if i == 0 and e.template_slide_index == profile.cover_slide_index:
            continue
        cs = _content_for(e.content_slide_order, content)
        if cs is None or cs.intent == "section":
            continue
        if cs.intent == "agenda" and e.template_slide_index in agenda_designs:
            continue                                   # the template's own contents page (_enforce_agenda)
        design = by_index.get(e.template_slide_index)
        if design is not None and _design_fits(design, cs) and _safe_for(design, cs):
            continue
        choice = _choose_design(cs, profile, out[:i] + out[i + 1:], i, rng)
        if choice is None and (design is None or not _safe_for(design, cs)):
            near = {out[k].template_slide_index for k in (i - 1, i + 1) if 0 <= k < len(out)}
            choice = _safe_design(cs, profile, near)       # last resort: a plain title + body design
        if choice == e.template_slide_index:
            continue
        if choice is None:
            log.warning("Pos %d: design %d does not fit content slide %d ('%s') and no other design does -> kept",
                        i + 1, e.template_slide_index, cs.order, cs.title)
            continue
        log.warning("Pos %d: design %d cannot carry content slide %d ('%s') -> design %d", i + 1,
                    e.template_slide_index, cs.order, cs.title, choice)
        e.rationale = (e.rationale + " | " if e.rationale else "") + \
            f"moved from design {e.template_slide_index}: it could not carry this content"
        e.template_slide_index = choice
    return out


def _append_closing(kept: list[SequenceEntry], profile: TemplateProfile) -> list[SequenceEntry]:
    """The template's last slide is ALWAYS the final slide, unchanged, and appears nowhere else."""
    kept = [e for e in kept if e.template_slide_index != profile.closing_slide_index]
    if profile.closing_slide_index is not None:
        kept.append(SequenceEntry(position=0, template_slide_index=profile.closing_slide_index,
                                  content_slide_order=None,
                                  rationale="Template's last slide, always the final slide (copied unchanged)."))
    return kept


def _validate_sequence(sequence: DeckSequence, profile: TemplateProfile, content: ContentDeck) -> DeckSequence:
    # only real input-template slides: a bare-layout fallback pick is dropped here and its content is put
    # back on a fitting template slide by _complete_and_fit
    usable = {s.index for s in _template_designs(profile)}
    if profile.cover_slide_index is not None:
        usable.add(profile.cover_slide_index)
    kept = []
    for entry in sorted(sequence.slides, key=lambda e: e.position):
        if entry.template_slide_index == profile.closing_slide_index:
            continue                                   # appended by code as the final slide
        if entry.template_slide_index not in usable:
            log.warning("Planner chose template slide %d at position %d, which is not a usable input-template "
                        "slide -> dropped (its content is re-placed)", entry.template_slide_index, entry.position)
            continue
        kept.append(entry)
    kept = _enforce_cover(kept, profile, content)
    kept = _enforce_agenda(kept, profile, content)     # contents page: template's own contents slide, position 2
    rng = _rng()                                       # one seeded generator per deck
    kept = _complete_and_fit(kept, profile, content, rng)   # no contentless/duplicate entries, nothing left out
    kept = _enforce_sections(kept, profile, content)   # dividers placed + on divider designs
    kept = _diversify_designs(kept, profile, content, rng)  # template-only rotation, no look-alikes back to back
    kept = _append_closing(kept, profile)              # template's last slide, unchanged, always last
    for position, entry in enumerate(kept, start=1):
        entry.position = position
    sequence.slides = kept

    placed = {e.content_slide_order for e in kept}
    missing = [c.order for c in content.slides if c.order not in placed]
    if missing:
        log.warning("Content slides not placed by planner: %s", missing)
    if sequence.uncovered_key_message_ids:
        log.warning("Key messages reported uncovered: %s", sequence.uncovered_key_message_ids)
    valid_parts = {(m.part, m.shape_id) for m in profile.master_text_shapes}
    sequence.master_fills = [m for m in sequence.master_fills if (m.part, m.shape_id) in valid_parts]
    return sequence


def _validate_fill(fill: SlideFill, slide: SlideProfile, position: int, is_cover: bool = False,
                   is_section_separator: bool = False) -> SlideFill:
    shapes = {s.shape_id: s for s in slide.shapes}
    content_ids = {s.shape_id for s in slide.shapes if s.cls == "content"}

    text_fills = []
    for tf in fill.text_fills:
        shape = shapes.get(tf.shape_id)
        if shape is None or tf.shape_id not in content_ids or not shape.paragraphs:
            log.warning("Pos %d: text fill for non-content/unknown shape #%d dropped", position, tf.shape_id)
            continue
        if is_cover and not is_cover_editable(shape):
            log.warning("Pos %d: cover slide - fill for non-title/subtitle/date shape #%d dropped "
                        "(title-slide exact-copy rule)", position, tf.shape_id)
            continue
        last = len(shape.paragraphs) - 1
        for para in tf.paragraphs:
            para.style_ref = min(max(para.style_ref, 0), last)
        text_fills.append(tf)
    fill.text_fills = text_fills

    table_fills = []
    for tb in fill.table_fills:
        shape = shapes.get(tb.shape_id)
        if shape is None or shape.table is None or tb.shape_id not in content_ids:
            log.warning("Pos %d: table fill for non-table shape #%d dropped", position, tb.shape_id)
            continue
        if is_cover:
            log.warning("Pos %d: cover slide - table fill for shape #%d dropped "
                        "(title-slide exact-copy rule)", position, tb.shape_id)
            continue
        if is_section_separator:
            log.warning("Pos %d: section-separator slide - table fill for shape #%d dropped "
                        "(minimal-fill rule)", position, tb.shape_id)
            continue
        cols = shape.table.cols
        tb.rows = [(row + [""] * cols)[:cols] for row in tb.rows]
        table_fills.append(tb)
    fill.table_fills = table_fills

    fill.chart_fills = [c for c in fill.chart_fills if shapes.get(c.shape_id) and shapes[c.shape_id].chart]
    if is_cover and fill.chart_fills:
        log.warning("Pos %d: cover slide - %d chart fill(s) dropped (title-slide exact-copy rule)",
                    position, len(fill.chart_fills))
        fill.chart_fills = []
    if is_section_separator and fill.chart_fills:
        log.warning("Pos %d: section-separator slide - %d chart fill(s) dropped (minimal-fill rule)",
                    position, len(fill.chart_fills))
        fill.chart_fills = []

    if fill.remove_shape_ids and not slide.analysis.items_removable:
        log.warning("Pos %d: removal requested on non-removable design -> ignored", position)
        fill.remove_shape_ids = []
    texted = {tf.shape_id for tf in fill.text_fills if any(p.text.strip() for p in tf.paragraphs)}
    fill.remove_shape_ids = [i for i in fill.remove_shape_ids
                             if i in shapes and shapes[i].item_index is not None and i not in texted]
    if is_cover and fill.remove_shape_ids:
        log.warning("Pos %d: cover slide - item removal ignored (title-slide exact-copy rule)", position)
        fill.remove_shape_ids = []
    if is_section_separator and fill.remove_shape_ids:
        log.warning("Pos %d: section-separator slide - item removal ignored (minimal-fill rule)", position)
        fill.remove_shape_ids = []

    filled = {f.shape_id for f in fill.text_fills} | {f.shape_id for f in fill.table_fills} | \
             {f.shape_id for f in fill.chart_fills} | set(fill.remove_shape_ids)
    unfilled = sorted(content_ids - filled)
    if unfilled:
        log.warning("Pos %d (template %d): content shapes left unfilled %s -> will be cleared",
                    position, slide.index, unfilled)
    return fill


# ----------------------------------------------------------------------
# Deterministic cover fill (template has a real cover)
# ----------------------------------------------------------------------

_MONTH_YEAR_RE = re.compile(
    r"\b(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(t|tember)?|oct(ober)?|"
    r"nov(ember)?|dec(ember)?)\.?\s*,?\s*(19|20)\d{2}\b", re.IGNORECASE)

def _planner_chunk() -> int:
    try:
        return max(8, int(os.environ.get("PLANNER_CHUNK_SLIDES") or 24))
    except ValueError:
        return 24

def _chunks(content: ContentDeck, size: int) -> list[list[ContentSlide]]:
    """Contiguous groups of content slides, cut at section dividers where possible, at most `size` each."""
    groups: list[list[ContentSlide]] = []
    current: list[ContentSlide] = []
    for cs in sorted(content.slides, key=lambda c: c.order):
        if current and (len(current) >= size or (cs.intent == "section" and len(current) >= size // 2)):
            groups.append(current)
            current = []
        current.append(cs)
    if current:
        groups.append(current)
    return groups


def cover_date_text(content: ContentDeck) -> str:
    """'Month Year' for the cover date field: taken from the content when it states one, else today."""
    m = _MONTH_YEAR_RE.search(content.date_author_line or "")
    return m.group(0).strip() if m else datetime.now().strftime("%B %Y")


def section_fill(slide: SlideProfile, profile: TemplateProfile, cs: ContentSlide, number: int) -> SlideFill:
    """A divider keeps its template design; only the section name (and a '01'-style number when the
    design has one) is written. Every other content text is cleared by the engine; art stays."""
    title_id = profile.section_title_shape_ids.get(slide.index)
    shapes = {s.shape_id: s for s in slide.shapes}
    text_fills = []
    if title_id is not None and title_id in shapes:
        text_fills.append(TextFill(shape_id=title_id, paragraphs=[ParaFill(text=cs.title or "", style_ref=0)]))
    for num_id in profile.section_number_shape_ids.get(slide.index, []):
        old = (shapes[num_id].text or "").strip() if num_id in shapes else ""
        width = len(re.sub(r"\D", "", old)) or 1
        text = str(number).zfill(width) + ("." if old.endswith(".") else "")
        text_fills.append(TextFill(shape_id=num_id, paragraphs=[ParaFill(text=text, style_ref=0)]))
    removals = list(profile.cover_note_shape_ids) if slide.index == profile.cover_slide_index else []
    return SlideFill(text_fills=text_fills, table_fills=[], chart_fills=[], remove_shape_ids=removals,
                     speaker_notes=cs.speaker_notes or f"Section {number}: {cs.title}.",
                     mapping_notes="Deterministic section divider: section title only.")


def remove_cover_notes() -> bool:
    return (os.environ.get("COVER_REMOVE_INSTRUCTION_NOTES") or "true").strip().lower() in {"1", "true", "yes", "y"}


def cover_fill(slide: SlideProfile, profile: TemplateProfile, content: ContentDeck) -> SlideFill:
    """The cover keeps its exact design; only its DATA changes: title -> deck title, subtitle -> deck
    subtitle, date field -> month/year. No LLM involved, so nothing else on the slide can be touched."""
    cover_content = next((c for c in content.slides if c.intent == "cover"), None)
    title = (cover_content.title if cover_content and cover_content.title else content.deck_title).strip()
    subtitle = (cover_content.subtitle if cover_content and cover_content.subtitle else content.deck_subtitle) or ""
    shapes = {s.shape_id: s for s in slide.shapes}
    text_fills = [TextFill(shape_id=profile.cover_title_shape_id, paragraphs=[ParaFill(text=title, style_ref=0)])]
    sub_id = profile.cover_subtitle_shape_id
    if sub_id is not None and sub_id in shapes:
        text_fills.append(TextFill(shape_id=sub_id, paragraphs=[ParaFill(text=subtitle.strip(), style_ref=0)]))
    for date_id in profile.cover_date_shape_ids:
        if date_id in shapes:
            text_fills.append(TextFill(shape_id=date_id, paragraphs=[ParaFill(text=cover_date_text(content),
                                                                               style_ref=0)]))
    removals = list(profile.cover_note_shape_ids) if remove_cover_notes() else []
    if removals:
        log.info("Cover: removing template instruction note(s) %s (set COVER_REMOVE_INSTRUCTION_NOTES=false "
                 "to keep them)", removals)
    return SlideFill(text_fills=text_fills, table_fills=[], chart_fills=[], remove_shape_ids=removals,
                     speaker_notes=cover_content.speaker_notes if cover_content else "",
                     mapping_notes="Deterministic cover fill: title/subtitle/date only; design untouched.")


# ----------------------------------------------------------------------
# Agent calls
# ----------------------------------------------------------------------

def plan_sequence(agents: AzureAgents, profile: TemplateProfile, content: ContentDeck) -> DeckSequence:
    """Deck planner. Short decks: one call. Long decks: one call per chunk of slides (storyline order), each
    told how often every design has been used so far (uses_so_far) and which design ended the previous
    chunk - so a long deck is planned as varied as a short one. Only real template slides are offered."""
    masters = [m.model_dump() for m in profile.master_text_shapes]
    cards = [c for c in catalog(profile) if c.get("source") != "layout_fallback"]
    groups = _chunks(content, _planner_chunk())
    uses: dict[int, int] = {}
    entries: list[SequenceEntry] = []
    master_fills, uncovered = [], []
    for n, group in enumerate(groups, start=1):
        for card in cards:
            card["uses_so_far"] = uses.get(card["template_slide_index"], 0)
        chunk = content.model_copy(update={"slides": group})
        prev = entries[-1].template_slide_index if entries else None
        prompt = (
            f"DECK: title='{content.deck_title}', subtitle='{content.deck_subtitle}', line='{content.date_author_line}'\n"
            + (f"PART {n} of {len(groups)}: plan exactly these {len(group)} content slides, in this order. "
               f"The previous part ended on design {prev}; do not start with it or a look-alike. "
               f"{'The cover is planned in part 1.' if n > 1 else ''}\n" if len(groups) > 1 else "")
            + f"\nCONTENT:\n{chunk.model_dump_json()}\n\n"
            f"TEMPLATE CATALOG:\n{json.dumps(cards, ensure_ascii=False)}\n\n"
            f"MASTER/LAYOUT TEXT:\n{json.dumps(masters, ensure_ascii=False)}"
        )
        part = agents.run(planner_spec(), prompt, label=f"deck sequence {n}/{len(groups)}")
        for e in sorted(part.slides, key=lambda e: e.position):
            e.position = len(entries) + 1
            entries.append(e)
            uses[e.template_slide_index] = uses.get(e.template_slide_index, 0) + 1
        if n == 1:
            master_fills = part.master_fills
        uncovered.extend(part.uncovered_key_message_ids)
    sequence = DeckSequence(slides=entries, master_fills=master_fills, uncovered_key_message_ids=uncovered)
    sequence = _validate_sequence(sequence, profile, content)
    log.info("Sequence (%d slides, %d planner call(s)): %s", len(sequence.slides), len(groups),
             [(e.position, e.template_slide_index, e.content_slide_order) for e in sequence.slides])
    return sequence


def _content_for(entry_order: int | None, content: ContentDeck) -> ContentSlide | None:
    return next((c for c in content.slides if c.order == entry_order), None)


def map_slide(agents: AzureAgents, slide: SlideProfile, planned: PlannedSlide, content: ContentDeck,
              neighbours: dict, cover_inferred: bool = False) -> SlideFill:
    content_slide = _content_for(planned.content_slide_order, content)
    cover_mode = "COVER MODE: stand-in (template has no cover; this slide is a repurposed design)\n" \
        if cover_inferred and planned.position == 1 else ""
    prompt = (
        f"{cover_mode}"
        f"DECK: title='{content.deck_title}', subtitle='{content.deck_subtitle}', "
        f"line='{content.date_author_line}', audience='{content.audience}'\n"
        f"POSITION {planned.position} | previous: '{neighbours.get('prev', '')}' | next: '{neighbours.get('next', '')}'\n"
        f"PLANNER RATIONALE: {planned.rationale}\n\n"
        f"SLIDE SPEC:\n{json.dumps(fill_spec(slide), ensure_ascii=False)}\n\n"
        f"CONTENT FOR THIS SLIDE:\n{content_slide.model_dump_json() if content_slide else 'none (structural slide; use deck info)'}"
    )
    fill = agents.run(mapper_spec(), prompt, label=f"pos {planned.position} (tpl {slide.index})")
    return _validate_fill(fill, slide, planned.position, is_cover=planned.position == 1,
                          is_section_separator=is_section_separator(slide))


def _neighbours(plan_slides: list[PlannedSlide], content: ContentDeck) -> dict[int, dict]:
    titles = {p.position: ((_content_for(p.content_slide_order, content).title or "")
                           if _content_for(p.content_slide_order, content) else "") for p in plan_slides}
    return {p.position: {"prev": titles.get(p.position - 1, ""), "next": titles.get(p.position + 1, "")}
            for p in plan_slides}


def _item_paragraphs(cs: ContentSlide) -> list[str]:
    paras: list[str] = []
    for item in cs.items:
        lead = f"**{item.heading.strip()}:** " if item.heading.strip() and item.body.strip() else \
            (f"**{item.heading.strip()}**" if item.heading.strip() else "")
        if lead or item.body.strip():
            paras.append((lead + item.body.strip()).strip())
        paras.extend(b.strip() for b in item.bullets if b.strip())
    if cs.table is not None:                             # only used when the design has no table of its own
        paras.extend(" | ".join(str(x) for x in row) for row in [cs.table.headers, *cs.table.rows] if any(row))
    if cs.chart is not None:
        for series in cs.chart.series:
            pairs = ", ".join(f"{c}: {v:g}" for c, v in zip(cs.chart.categories, series.values))
            paras.append(f"{series.name}: {pairs}" if series.name else pairs)
    if not paras and cs.subtitle:
        paras.append(cs.subtitle)
    return paras


def _has_body_text(fill: SlideFill, slide: SlideProfile) -> bool:
    """The fill writes visible text into at least one content box other than the title (or fills a table /
    chart). Fills of shapes that are also removed, of image placeholders and of empty paragraphs don't count."""
    shapes = {s.shape_id: s for s in slide.shapes}
    title = _title_shape(slide)
    removed = set(fill.remove_shape_ids)
    for tf in fill.text_fills:
        shape = shapes.get(tf.shape_id)
        if shape is None or shape is title or shape.role == "title" or tf.shape_id in removed \
                or is_image_placeholder(shape):
            continue
        if any(p.text.strip() for p in tf.paragraphs):
            return True
    return any(any(any(str(c).strip() for c in row) for row in t.rows) for t in fill.table_fills) or \
        bool(fill.chart_fills)


def _has_any_text(fill: SlideFill) -> bool:
    removed = set(fill.remove_shape_ids)
    return any(tf.shape_id not in removed and any(p.text.strip() for p in tf.paragraphs) for tf in fill.text_fills)


def _repeats(tf: TextFill, content_words: set[str]) -> bool:
    words = " ".join(p.text for p in tf.paragraphs).lower().split()
    return len(words) >= 4 and sum(w in content_words for w in words) / len(words) >= 0.6


def _fallback_fill(slide: SlideProfile, cs: ContentSlide, fill: SlideFill | None) -> SlideFill:
    """Deterministic fill used when the slot mapper failed or would leave a content slide showing nothing but
    its title: title -> slide title, the largest body-capable content shape -> every item as paragraphs."""
    title = _title_shape(slide)
    bodies = _body_capable(slide)
    fills = [tf for tf in (fill.text_fills if fill else []) if title is None or tf.shape_id != title.shape_id]
    text_fills = []
    if title is not None and cs.title:
        text_fills.append(TextFill(shape_id=title.shape_id, paragraphs=[ParaFill(text=cs.title, style_ref=0)]))
    paras = _item_paragraphs(cs)
    if bodies and paras:
        body = max(bodies, key=lambda s: s.capacity.max_chars)
        ref = 0                                          # the box's own first (lead) paragraph style
        text_fills.append(TextFill(shape_id=body.shape_id, paragraphs=[ParaFill(text=t, style_ref=ref) for t in paras]))
        # the body now carries every item: the mapper's other fills that repeat that content are dropped (the
        # same text twice on one slide), its other fills (labels, headings of their own) are kept
        content_words = set(" ".join(paras).lower().split())
        fills = [tf for tf in fills if tf.shape_id != body.shape_id and not _repeats(tf, content_words)]
    return SlideFill(text_fills=text_fills + fills, table_fills=fill.table_fills if fill else [],
                     chart_fills=fill.chart_fills if fill else [], remove_shape_ids=[],
                     speaker_notes=(fill.speaker_notes if fill and fill.speaker_notes else cs.speaker_notes),
                     mapping_notes="Deterministic fallback fill (blank-slide guard).")


MIN_CONTENT_COVERAGE = 0.4    # a fill must show >= 40% of what the slide could show (content vs room)


def _shown_chars(fill: SlideFill, slide: SlideProfile) -> int:
    """Characters the fill can actually show outside the title: each box counts at most its capacity
    (text beyond it is shortened by the engine), removed boxes count nothing."""
    shapes = {s.shape_id: s for s in slide.shapes}
    title = _title_shape(slide)
    removed = set(fill.remove_shape_ids)
    total = 0
    for tf in fill.text_fills:
        shape = shapes.get(tf.shape_id)
        if shape is None or shape is title or shape.role == "title" or tf.shape_id in removed:
            continue
        chars = sum(len(p.text.strip()) for p in tf.paragraphs)
        total += min(chars, shape.capacity.max_chars) if shape.capacity is not None else chars
    return total


def _shows_content(fill: SlideFill, slide: SlideProfile, cs: ContentSlide | None) -> bool:
    """A divider / title-only slide must show text; a content slide must show body text AND most of its
    content - a mapper that writes the items into a one-line label and leaves the main box empty, or keeps a
    few words of a long slide, does not pass."""
    if not _needs_body(cs):
        return _has_any_text(fill)
    if not _has_body_text(fill, slide):
        return False
    if fill.table_fills or fill.chart_fills:
        return True
    need = sum(len(t) for t in _item_paragraphs(cs))
    room = sum(s.capacity.max_chars for s in slide.shapes if s.cls == "content" and s.capacity is not None
               and s is not _title_shape(slide) and s.role != "title" and not is_image_placeholder(s))
    target = min(need, room) if room else need
    return not target or _shown_chars(fill, slide) >= MIN_CONTENT_COVERAGE * target


def _agenda_fill(slide: SlideProfile, cs: ContentSlide, fill: SlideFill | None,
                 pages: list[int] | None = None) -> SlideFill:
    """Code fill for the template's contents page: the title, then the section headings in serial order - one
    per agenda entry (item_index order; extra headings go into the last entry), or into the table (heading
    column; a '01'-style column renumbered 01, 02 ...; a page-number column = slide number of each section
    cover), or as paragraphs in the largest text box. Numbers / ordinals and the design stay as in the template."""
    names = [i.heading.strip() for i in cs.items if i.heading.strip()]
    if not names and cs.table is not None:
        names = [str(r[0]).strip() for r in cs.table.rows if r and str(r[0]).strip()]
    title = _title_shape(slide)
    text_fills = []
    if title is not None and cs.title:
        text_fills.append(TextFill(shape_id=title.shape_id, paragraphs=[ParaFill(text=cs.title, style_ref=0)]))
    table_fills = list(fill.table_fills) if fill else []
    tbl = next((sh for sh in slide.shapes if sh.cls == "content" and sh.table is not None
                and getattr(sh.table, "cols", 0)), None)
    if tbl is not None and names and not table_fills:
        cells, cols = getattr(tbl.table, "cells", None) or [], tbl.table.cols
        column = lambda c: [str(r[c]).strip() for r in cells if c < len(r) and str(r[c]).strip()]   # noqa: E731
        name_col = max(range(cols), key=lambda c: sum(len(re.sub(r"[^A-Za-z]", "", x)) for x in column(c)))
        num_cols = [c for c in range(cols) if c != name_col and column(c)
                    and all(re.fullmatch(r"\d{1,3}\.?", x) for x in column(c))]
        rows = []
        for k, name in enumerate(names):
            row = [""] * cols
            row[name_col] = name
            for c in num_cols:
                sample = column(c)[0]
                if re.fullmatch(r"0\d\.?", sample):            # ordinal: 01, 02 ...
                    row[c] = str(k + 1).zfill(2) + ("." if sample.endswith(".") else "")
                elif pages and k < len(pages):                  # page number of the section cover
                    row[c] = str(pages[k])
            rows.append(row)
        table_fills = [TableFill(shape_id=tbl.shape_id, rows=rows)]
    if table_fills:
        names = []                                   # the headings are in the table
    slots: dict[int, object] = {}
    for sh in slide.shapes:
        if sh.cls == "content" and sh.paragraphs and sh is not title and sh.role not in ("title", "number", "ordinal") \
                and sh.item_index is not None and not is_image_placeholder(sh) and not sh.table:
            slots.setdefault(sh.item_index, sh)
    if slots and names:
        order = sorted(slots)
        for k, idx in enumerate(order[:len(names)]):
            extra = names[len(order):] if k == len(order) - 1 else []
            text_fills.append(TextFill(shape_id=slots[idx].shape_id,
                                       paragraphs=[ParaFill(text=t, style_ref=0) for t in [names[k], *extra]]))
    elif names:
        boxes = _body_capable(slide) or [sh for sh in slide.shapes if sh.cls == "content" and sh.paragraphs
                                         and sh is not title and sh.role != "title" and not is_image_placeholder(sh)
                                         and not sh.table]
        if boxes:
            box = max(boxes, key=lambda sh: sh.capacity.max_chars if sh.capacity is not None else 0)
            text_fills.append(TextFill(shape_id=box.shape_id, paragraphs=[ParaFill(text=t, style_ref=0) for t in names]))
    return SlideFill(text_fills=text_fills, table_fills=table_fills, chart_fills=[], remove_shape_ids=[],
                     speaker_notes=(fill.speaker_notes if fill else "") or cs.speaker_notes,
                     mapping_notes="Deterministic contents/agenda fill.")


def _secure_slide(p: PlannedSlide, cs: ContentSlide | None, profile: TemplateProfile,
                  plan_slides: list[PlannedSlide], section_no: int, avoid_current: bool = False) -> bool:
    """Blank-slide guard for one mapped slide. A content slide must show body text (a divider its title):
      1. the slot mapper's fill, if it does;
      2. else a deterministic fill on the same design (title + every item into the largest body box);
      3. else the slide moves to the safest design (_safe_design) and gets the deterministic fill there.
    Returns False only when no design in the template can show the slide."""
    by_index = {s.index: s for s in profile.slides}
    slide = by_index[p.template_slide_index]
    if cs is not None and cs.intent == "agenda" and p.template_slide_index in _agenda_designs(profile):
        # the contents page never leaves the template's contents slide; if the mapper's fill shows no entries,
        # the section headings are written into it by code
        has_table = any(sh.cls == "content" and sh.table is not None for sh in slide.shapes)
        table_ok = any(any(any(str(c).strip() for c in row) for row in t.rows) for t in p.fill.table_fills)
        if not avoid_current and (table_ok if has_table else _has_body_text(p.fill, slide)):
            return True                              # a table contents slide needs its table filled
        pages = sorted(q.position for q in plan_slides if q.template_slide_index in profile.section_slide_indices)
        fill = _validate_fill(_agenda_fill(slide, cs, None if avoid_current else p.fill, pages), slide, p.position)
        ok = _has_body_text(fill, slide) or bool(fill.table_fills)
        if ok:
            log.warning("Pos %d: contents page filled by code (section headings in serial order)", p.position)
            p.fill = fill
        else:
            log.error("Pos %d: contents slide %d has no box for the section headings", p.position,
                      p.template_slide_index)
        return ok
    if not avoid_current and _shows_content(p.fill, slide, cs):
        return True
    if cs is None:
        log.error("Pos %d (template %d): structural slide without content would be blank", p.position,
                  p.template_slide_index)
        return False
    if not avoid_current:
        fill = _validate_fill(_fallback_fill(slide, cs, p.fill), slide, p.position,
                              is_section_separator=is_section_separator(slide))
        if _shows_content(fill, slide, cs):
            log.warning("Pos %d (template %d): mapper left '%s' without (most of) its content -> deterministic "
                        "fill (blank-slide guard)", p.position, p.template_slide_index, cs.title)
            p.fill = fill
            return True
    near = {q.template_slide_index for q in plan_slides if abs(q.position - p.position) == 1}
    design = _safe_design(cs, profile, near, {p.template_slide_index} if avoid_current else None)
    if design is None:
        log.error("Pos %d: no template design can show '%s'", p.position, cs.title)
        return False
    slide = by_index[design]
    if cs.intent == "section" and design in profile.section_title_shape_ids:
        p.fill, p.kind = section_fill(slide, profile, cs, max(section_no, 1)), "section"
    else:
        p.fill, p.kind = _validate_fill(_fallback_fill(slide, cs, None), slide, p.position), ""
    log.warning("Pos %d: design %d cannot show '%s' -> moved to design %d with a deterministic fill "
                "(blank-slide guard)", p.position, p.template_slide_index, cs.title, design)
    p.rationale = (p.rationale + " | " if p.rationale else "") + \
        f"moved from design {p.template_slide_index} by the blank-slide guard"
    p.template_slide_index = design
    return _shows_content(p.fill, slide, cs)


def repair_blank_slides(plan: SlidePlan, positions: list[int], profile: TemplateProfile,
                        content: ContentDeck) -> SlidePlan:
    """Post-build blank-slide repair (the built deck is the ground truth). Each slide found blank in the built
    .pptx is moved to the safest design with a deterministic fill. Slides are NEVER removed or reordered: the
    content agent's slide-by-slide flow is kept, and a slide that cannot be repaired stays in the deck and is
    logged (and reported by deck_checks) so it can be found and fixed."""
    for p in plan.slides:
        if p.position not in positions:
            continue
        cs = _content_for(p.content_slide_order, content)
        number = 1 + sum(1 for q in plan.slides if q.position < p.position and q.kind == "section")
        if cs is None or not _secure_slide(p, cs, profile, plan.slides, number, avoid_current=True):
            log.error("Pos %d (template %d, content slide %s): blank slide could not be repaired -> KEPT",
                      p.position, p.template_slide_index, p.content_slide_order)
    return plan


_P_TXBODY = "{http://schemas.openxmlformats.org/presentationml/2006/main}txBody"
_A_TBL = "{http://schemas.openxmlformats.org/drawingml/2006/main}tbl"


def _protect_missing_shapes(profile: TemplateProfile) -> None:
    """Every content box of the profile must really exist on its slide, in the form the engine fills it (a text
    box with a txBody, a table with an a:tbl). A box that is not on the slide itself - SmartArt text, a box seen
    through the layout, a stale profile entry - makes engine.build_deck crash in _text_body / fill_table
    ('NoneType' object has no attribute 'find'), both when it is filled and when it is cleared. Such a box is
    marked cls='fixed' here, so no fill is ever planned for it and the engine leaves it alone."""
    from pptx import Presentation                         # local import: only needed for this check
    files: dict[str, object] = {}

    def slide_element(sp: SlideProfile):
        path = getattr(sp, "source_file", None) or profile.source_file
        number = (getattr(sp, "source_index", 0) or sp.index) if getattr(sp, "source_file", None) else sp.index
        if not path or not os.path.exists(path):
            return None
        if path not in files:
            files[path] = Presentation(path)
        slides = list(files[path].slides)
        return slides[number - 1]._element if 0 < number <= len(slides) else None

    marked = 0
    for sp in profile.slides:
        if sp.is_synthetic_layout:
            continue
        try:
            sld = slide_element(sp)
        except Exception as exc:                          # unreadable file: keep the profile as it is
            log.warning("Shape check skipped for template slide %d (%s: %s)", sp.index, type(exc).__name__, exc)
            continue
        if sld is None:
            continue
        for sh in sp.shapes:
            if sh.cls != "content" or getattr(sh, "generated", False):
                continue                                  # generated body boxes are created by the engine
            found = sld.xpath(f".//p:cNvPr[@id='{sh.shape_id}']")
            element = found[0].getparent().getparent() if found else None
            ok = element is not None and (element.find(".//" + _A_TBL) is not None if sh.table is not None
                                          else element.find(_P_TXBODY) is not None or not sh.paragraphs)
            if not ok:
                sh.cls = "fixed"
                marked += 1
                log.warning("Template slide %d: content shape #%d (%r) is not a fillable box on the slide itself "
                            "-> left untouched", sp.index, sh.shape_id, (sh.text or "")[:40])
    if marked:
        log.warning("%d profiled content shape(s) are not on their slide and will not be filled", marked)


def build_plan(agents: AzureAgents, profile: TemplateProfile, content: ContentDeck, work_dir) -> SlidePlan:
    """Deck planner (sequence + layout selection), then the slot mapper concurrently across slides."""
    _protect_missing_shapes(profile)                      # never plan a fill for a box the engine cannot find
    sequence = plan_sequence(agents, profile, content)
    by_index = {s.index: s for s in profile.slides}
    empty = SlideFill(text_fills=[], table_fills=[], chart_fills=[], remove_shape_ids=[], speaker_notes="", mapping_notes="")
    planned = [PlannedSlide(position=e.position, template_slide_index=e.template_slide_index,
                            content_slide_order=e.content_slide_order, rationale=e.rationale, fill=empty)
               for e in sequence.slides]
    neighbours = _neighbours(planned, content)

    # 1. Identify which slides require an LLM slot-mapper call vs deterministic fill
    to_map: list[PlannedSlide] = []
    for p in planned:
        if p.template_slide_index == profile.closing_slide_index and p.position == len(planned):
            continue
        if p.position == 1 and p.template_slide_index == profile.cover_slide_index:
            continue
        cs = _content_for(p.content_slide_order, content)
        if cs is not None and cs.intent == "section" and p.template_slide_index in profile.section_title_shape_ids:
            continue
        to_map.append(p)

    # 2. Run independent slot-mapper LLM calls concurrently (identical inputs and prompts per slide)
    def _map_one(p: PlannedSlide) -> None:
        slide = by_index[p.template_slide_index]
        cs = _content_for(p.content_slide_order, content)
        try:
            p.fill = map_slide(agents, slide, p, content, neighbours[p.position],
                               cover_inferred=profile.cover_inferred)
        except Exception as exc:                     # never let one failed mapping become an empty slide
            if cs is None:
                raise
            log.error("Pos %d: slot mapper failed (%s: %s) -> deterministic fill", p.position, type(exc).__name__, exc)
            p.fill = empty

    if to_map:
        workers = min(6, len(to_map))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="mapper") as pool:
            list(pool.map(_map_one, to_map))

    # 3. Apply deterministic fills and blank-slide guards in strict presentation order
    section_no = 0
    for p in planned:
        if p.template_slide_index == profile.closing_slide_index and p.position == len(planned):
            p.kind = "closing"
            p.fill = empty.model_copy(update={"mapping_notes": "Template's last slide: copied unchanged."})
            log.info("Pos %d: template's last slide %d appended unchanged", p.position, p.template_slide_index)
            continue
        if (p.position == 1 and profile.cover_title_shape_id is not None
                and p.template_slide_index == profile.cover_slide_index):
            p.fill = cover_fill(by_index[p.template_slide_index], profile, content)
            log.info("Pos 1: template cover filled deterministically (%d text fields)", len(p.fill.text_fills))
            continue
        if p.position == 1 and p.template_slide_index == profile.cover_slide_index:
            log.info("Pos 1: template cover has no title text -> copied unchanged")
            continue
        cs = _content_for(p.content_slide_order, content)
        if cs is not None and cs.intent == "section" and p.template_slide_index in profile.section_title_shape_ids:
            section_no += 1
            p.fill = section_fill(by_index[p.template_slide_index], profile, cs, section_no)
            p.kind = "section"
            log.info("Pos %d: section divider %d '%s' on template design %d", p.position, section_no, cs.title,
                     p.template_slide_index)
            _secure_slide(p, cs, profile, planned, section_no)
            continue
        if cs is not None and cs.intent == "section":
            section_no += 1
        _secure_slide(p, cs, profile, planned, section_no)

    plan = SlidePlan(deck_title=content.deck_title, master_fills=sequence.master_fills, slides=planned)
    path = work_dir / "slide_plan.json"
    path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    log.info("Slide plan saved: %s (%d slides)", path, len(plan.slides))
    return plan