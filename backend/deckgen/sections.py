"""Section dividers.

The content writer is asked to open every section with a divider, but an LLM does not do that reliably,
and some templates have no design flagged as a separator. This module makes it deterministic:

Divider designs (always copied from the template, never generated), in order of preference:
  1. designs flagged section_separator (image-heavy, at most one short text)
  2. designs the analyst categorised as section / divider / chapter
  3. other image-heavy, title-only designs (no table/chart, <= 1 item, few text boxes)
  4. the template's cover design itself (a title-over-art page is the closest thing to a divider)

Sections of the deck:
  * if the content writer emitted intent=section slides, they define the sections (content placed before
    the first one gets its own section);
  * otherwise sections are derived from the SOURCE document's heading structure (each content slide's
    source_refs -> its top-level heading), else from the agenda items (title word overlap), else the agenda
    order, else one section for the whole body;
  * divider titles reuse the agenda wording when they match an agenda item, so agenda and dividers agree.
"""

import re

from deckgen.catalog import is_section_separator, usable_slides
from deckgen.log import get_logger
from deckgen.schemas import (ContentDeck, ContentItem, ContentSlide, ContentTable, ExtractedDocument, ShapeProfile,
                             SlideProfile, TemplateProfile)

log = get_logger(__name__)

_DIVIDER_CAT = re.compile(r"section|divider|separator|chapter|transition|break", re.IGNORECASE)
_NOT_DIVIDER_CAT = re.compile(r"agenda|contents|closing|thank|instruction|library|index|cover", re.IGNORECASE)
_NUMBER_TEXT = re.compile(r"^\s*0?\d{1,2}\s*\.?\s*$")
_STOP = {"the", "and", "of", "for", "to", "a", "an", "in", "on", "with", "&", "our", "your", "by", "at", "is"}

MAX_TITLE_WORDS = 8


# ======================================================================
# Template side: which designs are dividers
# ======================================================================

def _font(shape: ShapeProfile) -> float:
    sizes = [p.font_size_pt for p in shape.paragraphs if p.text.strip()] or [p.font_size_pt for p in shape.paragraphs]
    return max(sizes) if sizes else 0.0


def _no_data(slide: SlideProfile) -> bool:
    return not any(s.table or s.chart or s.kind == "smartart" for s in slide.shapes)


def _text_boxes(slide: SlideProfile) -> list[ShapeProfile]:
    return [s for s in slide.shapes if s.kind in ("text", "placeholder") and s.paragraphs
            and s.placeholder_type not in ("FOOTER", "DATE", "SLIDE_NUMBER") and s.cls != "master_field"]


def _divider_title(slide: SlideProfile) -> ShapeProfile | None:
    from deckgen.cover import is_fixed_text, is_note_text   # local import: cover imports catalog too
    best, best_score = None, float("-inf")
    for s in _text_boxes(slide):
        text = " ".join(s.text.split())
        if _NUMBER_TEXT.match(text) or (text and (is_fixed_text(text) or is_note_text(text))):
            continue
        score = _font(s) * 10 + (300 if s.role == "title" or s.placeholder_type in ("TITLE", "CENTER_TITLE") else 0) \
            + (50 if s.cls == "content" else 0)
        if score > best_score:
            best, best_score = s, score
    return best


_CLOSING_TEXT = re.compile(r"^\s*(thank\s*you|thanks|questions\??|q\s*&\s*a|contact( us)?|end)\W*$", re.IGNORECASE)


def _is_closing_like(slide: SlideProfile) -> bool:
    """A closing page ('Thank you', 'Questions?') is never a divider, whatever the analyst called it."""
    return any(_CLOSING_TEXT.match(s.text or "") for s in _text_boxes(slide))


def _looks_like_divider(slide: SlideProfile) -> bool:
    content_text = [s for s in _text_boxes(slide) if s.cls == "content" and not _NUMBER_TEXT.match(s.text)]
    return (_no_data(slide) and slide.image_coverage_pct >= 0.25 and slide.analysis.item_count <= 1
            and len(content_text) <= 3 and not _NOT_DIVIDER_CAT.search(slide.analysis.category or ""))


def resolve_section_designs(profile: TemplateProfile) -> TemplateProfile:
    cover = profile.cover_slide_index
    real = [s for s in usable_slides(profile) if not s.is_synthetic_layout and not s.hidden and s.index != cover
            and not _NOT_DIVIDER_CAT.search(s.analysis.category or "") and not _is_closing_like(s)]
    tiers = [
        ("section_separator flag", [s for s in real if is_section_separator(s) and _no_data(s)]),
        ("analyst section/divider category", [s for s in real if _DIVIDER_CAT.search(s.analysis.category or "")
                                              and not _NOT_DIVIDER_CAT.search(s.analysis.category or "")
                                              and _no_data(s) and s.analysis.item_count <= 1]),
        ("image-heavy title-only design", [s for s in real if _looks_like_divider(s)]),
    ]
    chosen, why = [], ""
    for why, slides in tiers:
        chosen = [s for s in slides if _divider_title(s) is not None]
        if chosen:
            break
    by_index = {s.index: s for s in profile.slides}
    if not chosen and cover is not None and profile.cover_title_shape_id is not None:
        chosen, why = [by_index[cover]], "template cover design reused (template has no divider design)"

    profile.section_slide_indices = []
    profile.section_title_shape_ids = {}
    profile.section_number_shape_ids = {}
    for slide in chosen:
        if slide.index == cover:
            title_id = profile.cover_title_shape_id
        else:
            title = _divider_title(slide)
            title.cls, title.role, title.item_index = "content", "title", None
            title_id = title.shape_id
            slide.analysis.exclude = False
        numbers = [s.shape_id for s in _text_boxes(slide)
                   if s.shape_id != title_id and _NUMBER_TEXT.match(s.text or "")]
        profile.section_slide_indices.append(slide.index)
        profile.section_title_shape_ids[slide.index] = title_id
        profile.section_number_shape_ids[slide.index] = numbers
    if chosen:
        log.info("Section divider designs (%s): %s", why,
                 [(i, profile.section_title_shape_ids[i]) for i in profile.section_slide_indices])
    else:
        log.error("Template has no usable divider design and no cover title - section dividers impossible")
    return profile


# ======================================================================
# Content side: every section gets a divider
# ======================================================================

def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _STOP and len(w) > 1}


def _overlap(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


def title_overlap(a: str, b: str) -> float:
    """Word overlap 0..1 between two titles (public helper for divider-design matching)."""
    return _overlap(a, b)


def clean_title(text: str) -> str:
    t = re.sub(r"\*\*|__|`", "", text or "")
    t = re.sub(r"^\s*(section|part|chapter)\s*\d+\s*[:.\-–]\s*", "", t, flags=re.IGNORECASE)
    t = re.sub(r"^\s*\d+(\.\d+)*\s*[.)\-:–]?\s+", "", t)
    t = t.split(":")[0] if len(t.split()) > MAX_TITLE_WORDS and ":" in t else t
    words = t.split()
    return " ".join(words[:MAX_TITLE_WORDS]).strip(" .,;:-")


_PAGE_CELL = re.compile(r"^\s*(p(age|g)?\.?\s*)?\d{1,3}\s*$", re.IGNORECASE)


def _agenda_names(agenda: ContentSlide | None) -> list[str]:
    """Section names exactly as the CONTENTS / agenda / index page lists them. The agenda may be written as
    items, as bullets, or - for templates whose contents page is a table (name | page number) - as table
    rows; page-number cells are skipped."""
    if agenda is None:
        return []
    names = [clean_title(i.heading or i.body) for i in agenda.items if (i.heading or i.body).strip()]
    if not names and agenda.table is not None:
        for row in agenda.table.rows:
            cell = next((c for c in row if c.strip() and not _PAGE_CELL.match(c)), "")
            if cell:
                names.append(clean_title(cell))
    if not names:
        for i in agenda.items:
            names.extend(clean_title(b) for b in i.bullets if b.strip())
    return [n for n in names if n]


def _match_agenda(text: str, agenda: list[str], floor: float = 0.34) -> int | None:
    best, idx = 0.0, None
    for i, name in enumerate(agenda):
        score = _overlap(text, name)
        if score > best:
            best, idx = score, i
    return idx if best >= floor else None


def _slide_text(c: ContentSlide) -> str:
    return " ".join([c.title or "", c.subtitle or ""] + [i.heading for i in c.items])


def _source_ancestors(document: ExtractedDocument | None) -> dict[str, str]:
    """section_id -> heading of its ancestor at the 'grouping level' (the shallowest heading level that
    has 2+ headings, so a single document-title H1 is skipped)."""
    if document is None or not document.sections:
        return {}
    levels = sorted({s.level for s in document.sections})
    group_level = next((lv for lv in levels if sum(1 for s in document.sections if s.level == lv) >= 2), None)
    if group_level is None:
        return {}
    out, current = {}, None
    for s in document.sections:
        if s.level == group_level:
            current = s.heading
        elif s.level < group_level:
            current = None
        if current:
            out[s.section_id] = current
    return out


def _group_runs(slides: list[ContentSlide], keys: list) -> list[tuple[object, list[ContentSlide]]]:
    groups: list[tuple[object, list[ContentSlide]]] = []
    for c, k in zip(slides, keys):
        if groups and groups[-1][0] == k:
            groups[-1][1].append(c)
        else:
            groups.append((k, [c]))
    return groups


def _infer_groups(body: list[ContentSlide], document, agenda: list[str], deck_title: str,
                  leading: bool = False) -> list[tuple[str, list]]:
    """leading=True: `body` is the content placed BEFORE the content writer's first divider, i.e. the
    opening section(s) - never spread over later agenda items."""
    if not body:
        return []
    # (a) source document heading structure
    ancestors = _source_ancestors(document)
    keys = []
    for c in body:
        key = next((ancestors[r] for r in c.source_refs if r in ancestors), None)
        if key is None:
            for item in c.items:
                key = next((ancestors[r] for r in item.source_refs if r in ancestors), None)
                if key:
                    break
        keys.append(key)
    if any(keys):
        for i, k in enumerate(keys):                       # unknown -> belongs to the previous section
            keys[i] = k or (keys[i - 1] if i else next(x for x in keys if x))
        groups = _group_runs(body, keys)
        if len(groups) >= 2 or not agenda or leading:
            return [(agenda[m] if (m := _match_agenda(str(k), agenda)) is not None else clean_title(str(k)), g)
                    for k, g in groups]
    if leading:
        return [(agenda[0] if agenda else clean_title(deck_title) or "Overview", body)]
    # (b) agenda items matched by slide wording
    if agenda:
        idx = [_match_agenda(_slide_text(c), agenda) for c in body]
        if any(i is not None for i in idx):
            for i, k in enumerate(idx):
                idx[i] = k if k is not None else (idx[i - 1] if i else 0)
            return [(agenda[k], g) for k, g in _group_runs(body, idx)]
        # (c) agenda order: split the body evenly over the agenda items
        n = min(len(agenda), len(body))
        size = len(body) / n
        keys = [min(n - 1, int(i / size)) for i in range(len(body))]
        return [(agenda[k], g) for k, g in _group_runs(body, keys)]
    # (d) one section for the whole body
    return [(clean_title(deck_title) or "Overview", body)]


def _section_slide(title: str, refs: list[str], number: int) -> ContentSlide:
    return ContentSlide(order=0, intent="section", content_shape="title_only", title=title, subtitle=None,
                        items=[], table=None, chart=None, key_message_ids=[], candidate_template_slides=[],
                        speaker_notes=f"Section {number}: {title}.", source_refs=sorted(set(refs)))


def ensure_sections(content: ContentDeck, document: ExtractedDocument | None = None) -> ContentDeck:
    """Rebuild the slide order as: cover, agenda (synced to the sections), [divider, its content slides]...
    Every section - including the first - gets exactly one divider, titled with the section name."""
    slides = sorted(content.slides, key=lambda c: c.order)
    cover = next((c for c in slides if c.intent == "cover"), None)
    agenda = next((c for c in slides if c.intent == "agenda"), None)
    # The template's own last slide always closes the deck (cover.resolve_closing), so a writer "closing" slide
    # is kept as an ordinary content slide (conclusion / next steps) at the end of the last section - its
    # content is never dropped and nothing is ever placed after the template's last slide.
    for c in slides:
        if c.intent == "closing":
            c.intent = "summary"
            if c.content_shape == "title_only" and not c.items:
                c.content_shape = "text"
    # A second cover / agenda from the writer is kept (nothing in content.json is ever removed) as an ordinary
    # content slide at its own place in the story.
    extras = [c for c in slides if c.intent in ("cover", "agenda") and c is not cover and c is not agenda]
    for c in extras:
        c.intent = "content"
        if c.content_shape == "title_only":
            c.content_shape = "text"
    if extras:
        log.warning("Writer produced %d extra cover / agenda slide(s) %s -> kept as content slides", len(extras),
                    [c.title for c in extras])
    special = {id(x) for x in [cover, agenda] if x is not None}
    body = [c for c in slides if id(c) not in special]
    agenda_names = _agenda_names(agenda)

    groups: list[tuple[str, list[ContentSlide]]] = []
    if any(c.intent == "section" for c in body):
        current_title, current = None, []
        orphan: list[ContentSlide] = []
        for c in body:
            if c.intent == "section":
                if current_title is not None:
                    groups.append((current_title, current))
                current_title, current = c.title or "", []
            elif current_title is None:
                orphan.append(c)
            else:
                current.append(c)
        if current_title is not None:
            groups.append((current_title, current))
        if orphan:
            groups = _infer_groups(orphan, document, agenda_names, content.deck_title, leading=True) + groups
        source = "content writer"
    else:
        groups = _infer_groups(body, document, agenda_names, content.deck_title)
        source = "derived from source headings / agenda"

    empty = [t for t, g in groups if not g]
    if empty:                                                 # kept: the writer's slide flow is never changed
        log.warning("Section divider(s) with no content after them (kept, reported by deck_checks): %s", empty)

    named = []
    if agenda_names and len(agenda_names) == len(groups):
        # the contents page lists exactly these sections, in this order: its wording is the divider title
        named = [(agenda_names[i], members) for i, (_, members) in enumerate(groups)]
        log.info("Section divider titles taken from the contents/agenda page (one entry per section)")
    else:
        for title, members in groups:
            m = _match_agenda(title, agenda_names, floor=0.5) if agenda_names else None
            # on the contents page -> its exact wording; not on it (or no contents page) -> own section name
            named.append((agenda_names[m] if m is not None else (clean_title(title) or "Overview"), members))
        if agenda_names:
            log.info("Contents page lists %d entries for %d sections; titles matched by wording where possible",
                     len(agenda_names), len(groups))
    # merge neighbours that ended up with the same name
    merged: list[tuple[str, list[ContentSlide]]] = []
    for title, members in named:
        if merged and merged[-1][0].lower() == title.lower():
            merged[-1][1].extend(members)
        else:
            merged.append((title, list(members)))

    ordered: list[ContentSlide] = [cover] if cover else []
    agenda = _sync_agenda(agenda, [t for t, _ in merged])
    if agenda:
        ordered.append(agenda)
    for n, (title, members) in enumerate(merged, start=1):
        refs = [r for c in members for r in c.source_refs]
        ordered.append(_section_slide(title, refs, n))
        ordered.extend(members)
    for order, c in enumerate(ordered, start=1):
        c.order = order
    content.slides = ordered
    log.info("Sections (%s): %d -> %s", source, len(merged), [t for t, _ in merged])
    return content


def _sync_agenda(agenda: ContentSlide | None, titles: list[str]) -> ContentSlide | None:
    """The contents / index slide lists exactly the sections that exist, in deck order, with the same
    wording as their dividers - no invented entries, none missing. With 2+ sections and no agenda from the
    writer, one is created."""
    if len(titles) < 2:
        return agenda
    if agenda is None:
        agenda = ContentSlide(order=0, intent="agenda", content_shape="list", title="Contents", subtitle=None,
                              items=[], table=None, chart=None, key_message_ids=[], candidate_template_slides=[],
                              speaker_notes="Overview of the sections of this presentation.", source_refs=[])
        log.warning("No contents/agenda slide from the writer -> created one for %d sections", len(titles))
    old = _agenda_names(agenda)
    if old != titles:
        log.info("Contents slide entries %s -> synced to the deck's sections %s", old, titles)
    agenda.items = [ContentItem(heading=t, body="", bullets=[], source_refs=[]) for t in titles]
    if agenda.table is not None:
        agenda.table = ContentTable(headers=agenda.table.headers, rows=[[t] + [""] * max(0, len(agenda.table.headers) - 1)
                                                                       for t in titles])
    agenda.content_shape = "list" if agenda.table is None else agenda.content_shape
    agenda.title = agenda.title or "Contents"
    return agenda


# ======================================================================
# Dense slides -> continuation slides (content is split, never cut)
# ======================================================================

MAX_ITEMS_PER_SLIDE = 6
MAX_CHARS_PER_SLIDE = 1400
MAX_TABLE_ROWS_PER_SLIDE = 10
_SPLITTABLE_SHAPES = {"text", "list", "other"}


def _item_chars(item: ContentItem) -> int:
    return len(item.heading) + len(item.body) + sum(len(b) for b in item.bullets)


def _chunks(items: list, sizes: list[int], max_n: int, max_chars: int) -> list[list]:
    out, cur, cur_chars = [], [], 0
    for item, size in zip(items, sizes):
        if cur and (len(cur) >= max_n or cur_chars + size > max_chars):
            out.append(cur)
            cur, cur_chars = [], 0
        cur.append(item)
        cur_chars += size
    if cur:
        out.append(cur)
    # avoid a lonely last chunk of one short item: rebalance with the previous chunk
    if len(out) >= 2 and len(out[-1]) == 1 and len(out[-2]) > 2:
        out[-1].insert(0, out[-2].pop())
    return out


def _continuation(c: ContentSlide, part: int, total: int, **changes) -> ContentSlide:
    title = c.title or ""
    data = c.model_dump()
    data.update(changes)
    data["title"] = title if part == 1 else f"{title} (cont.)" if title else None
    data["candidate_template_slides"] = list(c.candidate_template_slides)
    if part > 1:
        data["speaker_notes"] = f"Continuation ({part}/{total}) of '{title}'. " + (c.speaker_notes or "")
    return ContentSlide.model_validate(data)


def split_dense_slides(content: ContentDeck) -> ContentDeck:
    """No slide-count cap and no content loss: a text/list slide with more than MAX_ITEMS_PER_SLIDE items or
    MAX_CHARS_PER_SLIDE characters, and a table with more than MAX_TABLE_ROWS_PER_SLIDE rows, is split into
    consecutive slides ('Title (cont.)') in the same section, instead of being shrunk to an unreadable size
    or cut to fit one text box. Structured designs (process, pillars, timeline, ...) are never split - their
    item count is part of the design."""
    out: list[ContentSlide] = []
    split = []
    for c in sorted(content.slides, key=lambda x: x.order):
        if c.intent in ("content", "summary") and c.table is not None and len(c.table.rows) > MAX_TABLE_ROWS_PER_SLIDE \
                and c.chart is None:
            rows = c.table.rows
            parts = [rows[i:i + MAX_TABLE_ROWS_PER_SLIDE] for i in range(0, len(rows), MAX_TABLE_ROWS_PER_SLIDE)]
            out.extend(_continuation(c, n, len(parts), table={"headers": c.table.headers, "rows": p},
                                     items=[i.model_dump() for i in c.items] if n == 1 else [])
                       for n, p in enumerate(parts, start=1))
            split.append((c.title, len(parts)))
            continue
        if c.intent in ("content", "summary") and c.content_shape in _SPLITTABLE_SHAPES and c.table is None \
                and c.chart is None and c.items:
            sizes = [_item_chars(i) for i in c.items]
            if len(c.items) > MAX_ITEMS_PER_SLIDE or sum(sizes) > MAX_CHARS_PER_SLIDE:
                parts = _chunks(c.items, sizes, MAX_ITEMS_PER_SLIDE, MAX_CHARS_PER_SLIDE)
                if len(parts) > 1:
                    out.extend(_continuation(c, n, len(parts), items=[i.model_dump() for i in p])
                               for n, p in enumerate(parts, start=1))
                    split.append((c.title, len(parts)))
                    continue
        out.append(c)
    for order, c in enumerate(out, start=1):
        c.order = order
    content.slides = out
    if split:
        log.info("Dense slides split into continuation slides (no content cut): %s", split)
    return content


# ----------------------------------------------------------------------
# Slides without content: they can only render as a lone title on an empty design (a "blank" slide)
# ----------------------------------------------------------------------

def _has_content(c: ContentSlide) -> bool:
    items = any(i.heading.strip() or i.body.strip() or any(b.strip() for b in i.bullets) for i in c.items)
    table = c.table is not None and any(any(str(x).strip() for x in row) for row in [c.table.headers, *c.table.rows])
    chart = c.chart is not None and bool(c.chart.categories) and any(s.values for s in c.chart.series)
    return items or table or chart or bool((c.subtitle or "").strip())


def report_empty_slides(content: ContentDeck) -> ContentDeck:
    """Log content / summary / closing slides that carry no text besides their title. Nothing is removed or
    changed: the content agent's slide-by-slide flow is kept exactly, and such a slide is reported again by
    deck_checks if it renders as a blank page, so the team can fix it at the source."""
    empty = [f"{c.order}: {c.title or '(no title)'}" for c in content.slides
             if c.intent in ("content", "summary", "closing") and not _has_content(c)]
    if empty:
        log.warning("Content slides with nothing but a title (kept; they may render near-blank): %s", empty)
    return content
