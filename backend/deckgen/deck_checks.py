"""Post-build deck checks (no LLM)."""

import json
import re
from pathlib import Path

from lxml import etree
from pptx import Presentation

from deckgen import fonts
from deckgen.catalog import is_image_placeholder
from deckgen.log import get_logger
from deckgen.ooxml import EMU_PER_PT, NS
from deckgen.schemas import ContentDeck, SlidePlan, TemplateProfile

log = get_logger(__name__)

_R_ATTR = re.compile(r'\s(r:[a-zA-Z]+|xmlns:r)="[^"]*"')


def _canon(el) -> str:
    """Shape XML without relationship ids (they are renumbered when a slide is cloned)."""
    return _R_ATTR.sub("", etree.tostring(el, encoding="unicode"))


def _top_shapes(slide) -> dict[int, str]:
    out = {}
    for el in slide._element.find("p:cSld/p:spTree", NS):
        ids = el.xpath("./*/p:cNvPr/@id")
        if ids:
            out[int(ids[0])] = _canon(el)
    return out


def _texts(slide) -> list[tuple[int, str]]:
    found = []

    def walk(shapes):
        for sh in shapes:
            if sh.shape_type is not None and sh.shape_type.name == "GROUP":
                walk(sh.shapes)
                continue
            if sh.has_text_frame:
                found.append((sh.shape_id, sh.text_frame.text))
            if getattr(sh, "has_table", False) and sh.has_table:
                found.extend((sh.shape_id, c.text) for row in sh.table.rows for c in row.cells)

    walk(slide.shapes)
    return found


def _iter_text_shapes(shapes):
    for sh in shapes:
        if sh.shape_type is not None and sh.shape_type.name == "GROUP":
            yield from _iter_text_shapes(sh.shapes)
        elif sh.has_text_frame:
            yield sh


def _overflow(shape, profile_shape) -> str | None:
    """Measured height of the built text (explicit run sizes, the template's font for that box) vs the box's
    usable area from the template profile; None when it fits or cannot be measured."""
    cap = profile_shape.capacity if profile_shape is not None else None
    if cap is None or cap.grows_with_text or not profile_shape.wrap or not shape.text_frame.text.strip():
        return None
    width_pt, height_pt = cap.usable_width_pt, cap.usable_height_pt
    if width_pt <= 10 or height_pt <= 4:
        return None
    family = profile_shape.paragraphs[0].font_name if profile_shape.paragraphs else "Arial"
    needed, lines = 0.0, 0
    for p in shape.text_frame.paragraphs:
        sizes = [r.font.size.pt for r in p.runs if r.font.size is not None]
        if not sizes or not p.text.strip():
            continue                                    # inherited size: not measurable here
        size = max(sizes)
        bold = any(r.font.bold for r in p.runs)
        try:
            n = len(fonts.wrap_lines(p.text, family, size, width_pt * 0.97, bold))
        except Exception:
            n = max(1, int(len(p.text) * size * 0.5 / width_pt) + 1)
        needed += n * size * 1.15
        lines += n
    if lines > 1 and needed > height_pt * 1.08:          # one line always fits its own box
        return f"text needs ~{needed:.0f}pt of height, box has {height_pt:.0f}pt"
    return None


def _blank_slides(slides, profile: TemplateProfile, plan: SlidePlan,
                  content: ContentDeck | None) -> list[tuple[int, str]]:
    """(position, reason) for every generated slide that shows no content text (template labels and
    other fixed text do not count), or a content slide that shows only its title."""
    by_index = {s.index: s for s in profile.slides}
    orders = {c.order: c for c in (content.slides if content else [])}
    found = []
    for planned, slide in zip(plan.slides, slides):
        if planned.kind == "closing" or planned.position == 1:
            continue
        sp = by_index[planned.template_slide_index]
        content_ids = {s.shape_id for s in sp.shapes if s.cls == "content" and not is_image_placeholder(s)}
        title_ids = {s.shape_id for s in sp.shapes if s.role == "title"
                     or s.placeholder_type in ("TITLE", "CENTER_TITLE")}
        shown = [(sid, t) for sid, t in _texts(slide) if t.strip() and sid in content_ids]
        has_chart = any(getattr(sh, "has_chart", False) and sh.has_chart for sh in slide.shapes) and any(
            cf for cf in planned.fill.chart_fills)
        cs = orders.get(planned.content_slide_order)
        if not shown and not has_chart:
            found.append((planned.position, f"(template {planned.template_slide_index}) is blank"))
        elif cs is not None and cs.intent not in ("section", "cover") and (cs.items or cs.subtitle or cs.table) \
                and not has_chart and not any(sid not in title_ids for sid, _ in shown):
            found.append((planned.position, f"('{cs.title}') shows only its title - content missing"))
    return found


def find_blank_slides(deck_path: Path, profile: TemplateProfile, plan: SlidePlan,
                      content: ContentDeck | None = None) -> list[int]:
    """Positions of blank slides in the BUILT deck (used by the pipeline to repair and rebuild)."""
    try:
        slides = list(Presentation(str(deck_path)).slides)
        return [position for position, _ in _blank_slides(slides, profile, plan, content)]
    except Exception as exc:                          # detection is best effort; never blocks the output
        log.warning("Blank-slide scan failed (%s: %s)", type(exc).__name__, exc)
        return []


def check_deck(deck_path: Path, template_path: Path, profile: TemplateProfile, plan: SlidePlan,
               content: ContentDeck | None = None, work_dir: Path | None = None) -> dict:
    """Run every check, log what it finds and write deck_checks.json. Never raises: a failing check (or a
    crash inside the checker itself) is reported, and the pipeline goes on to publish the deck."""
    try:
        return _check_deck(deck_path, template_path, profile, plan, content, work_dir)
    except Exception as exc:                          # the checker must never block the output
        log.warning("Deck checks could not run (%s: %s) -> skipped", type(exc).__name__, exc)
        return {"errors": [], "warnings": [f"deck checks could not run: {exc}"]}


def _check_deck(deck_path: Path, template_path: Path, profile: TemplateProfile, plan: SlidePlan,
                content: ContentDeck | None, work_dir: Path | None) -> dict:
    deck = Presentation(str(deck_path))
    tpl = Presentation(str(template_path))
    slides = list(deck.slides)
    by_index = {s.index: s for s in profile.slides}
    errors: list[str] = []
    warnings: list[str] = []

    if len(slides) != len(plan.slides):
        errors.append(f"deck has {len(slides)} slides, plan has {len(plan.slides)}")

    # 1. slide 1 = template slide 1 (only title/subtitle/date may change; template notes may be removed)
    if slides and profile.cover_slide_index is not None:
        if plan.slides[0].template_slide_index != profile.cover_slide_index or profile.cover_slide_index != 1:
            errors.append("slide 1 is not template slide 1")
        editable = {profile.cover_title_shape_id, profile.cover_subtitle_shape_id, *profile.cover_date_shape_ids}
        removable = set(profile.cover_note_shape_ids)
        got, want = _top_shapes(slides[0]), _top_shapes(tpl.slides[profile.cover_slide_index - 1])
        for sid, xml in want.items():
            if sid in editable:
                continue
            if sid not in got:
                if sid not in removable:
                    errors.append(f"slide 1: template shape #{sid} missing")
            elif got[sid] != xml:
                errors.append(f"slide 1: template shape #{sid} was modified")
        if set(got) - set(want):
            errors.append(f"slide 1: unexpected shapes {sorted(set(got) - set(want))}")

    # 2. last slide = template's last slide, unchanged
    if profile.closing_slide_index is not None and slides:
        if plan.slides[-1].template_slide_index != profile.closing_slide_index or plan.slides[-1].kind != "closing":
            errors.append("last slide is not the template's last slide")
        else:
            src = tpl.slides[profile.closing_slide_index - 1]
            if _top_shapes(slides[-1]) != _top_shapes(src):
                errors.append("last slide differs from the template's last slide")
            if slides[-1].slide_layout.name != src.slide_layout.name:
                errors.append("last slide uses a different layout than the template's last slide")
        if any(p.template_slide_index == profile.closing_slide_index for p in plan.slides[:-1]):
            errors.append("the template's last slide design is also used before the end")

    # 3. blank slides: every generated slide must show text; content slides must show more than a title
    orders = {c.order: c for c in (content.slides if content else [])}
    for position, reason in _blank_slides(slides, profile, plan, content):
        errors.append(f"slide {position} {reason}")
    for planned in plan.slides:                       # kept as written, but worth fixing in the content agent
        cs = orders.get(planned.content_slide_order)
        if cs is not None and cs.intent in ("content", "summary", "closing") and not (
                cs.items or (cs.subtitle or "").strip() or cs.table is not None or cs.chart is not None):
            warnings.append(f"slide {planned.position} ('{cs.title}', content slide {cs.order}) has only a title "
                            f"in content.json - it shows the title alone")

    # 4. no back-to-back design repeats
    for a, b in zip(plan.slides, plan.slides[1:]):
        if a.template_slide_index == b.template_slide_index:
            warnings.append(f"slides {a.position}-{b.position} repeat design {a.template_slide_index}")

    # 5. sections + contents page
    sections = [(p.position, orders.get(p.content_slide_order)) for p in plan.slides
                if orders.get(p.content_slide_order) is not None and orders[p.content_slide_order].intent == "section"]
    for pos, cs in sections:
        nxt = next((p for p in plan.slides if p.position == pos + 1), None)
        nxt_cs = orders.get(nxt.content_slide_order) if nxt else None
        if nxt is None or nxt.kind == "closing" or (nxt_cs is not None and nxt_cs.intent == "section"):
            errors.append(f"section divider '{cs.title}' at slide {pos} has no content after it")
    agenda = next((c for c in orders.values() if c.intent == "agenda"), None)
    if agenda is not None and sections:
        listed = [i.heading for i in agenda.items]
        titles = [cs.title for _, cs in sections]
        if listed != titles:
            errors.append(f"contents page {listed} does not match the section titles {titles}")
    elif len(sections) >= 2:
        warnings.append("deck has several sections but no contents page")

    # 6. image/photo placeholders untouched
    for planned, slide in zip(plan.slides, slides):
        sp = by_index[planned.template_slide_index]
        now = dict(_texts(slide))
        for shape in sp.shapes:
            if is_image_placeholder(shape) and shape.shape_id in now and now[shape.shape_id] != shape.text:
                errors.append(f"slide {planned.position}: image placeholder #{shape.shape_id} "
                              f"({shape.text[:30]!r}) was overwritten")

    # 7. typography + measured overflow on generated (filled) shapes
    used_fonts: dict[str, int] = {}
    small = []
    overflow = []
    for planned, slide in zip(plan.slides, slides):
        if planned.kind == "closing":
            continue
        filled = {tf.shape_id for tf in planned.fill.text_fills}
        sp_shapes = {x.shape_id: x for x in by_index[planned.template_slide_index].shapes}
        for sh in _iter_text_shapes(slide.shapes):
            if sh.shape_id not in filled:
                continue
            for p in sh.text_frame.paragraphs:
                for r in p.runs:
                    if r.text.strip():
                        used_fonts[r.font.name or "(theme)"] = used_fonts.get(r.font.name or "(theme)", 0) + 1
                        if r.font.size is not None and r.font.size.pt < 9:
                            small.append((planned.position, sh.shape_id, r.font.size.pt))
            problem = _overflow(sh, sp_shapes.get(sh.shape_id))
            if problem:
                overflow.append(f"slide {planned.position} #{sh.shape_id}: {problem}")
    if small:
        warnings.append(f"{len(small)} text run(s) below 9pt: {small[:10]}")
    warnings.extend(overflow)
    explicit = [f for f in used_fonts if f != "(theme)"]
    if len(explicit) > 3:
        warnings.append(f"many explicit fonts in generated text: {sorted(explicit)}")

    report = {"slides": len(slides), "errors": errors, "warnings": warnings, "fonts_in_generated_text": used_fonts}
    if work_dir is not None:
        (Path(work_dir) / "deck_checks.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for w in warnings:
        log.warning("Deck check: %s", w)
    for e in errors:
        log.error("Deck check: %s", e)
    if errors:
        log.error("Deck checks found %d issue(s) and %d warning(s); the deck is still published - see %s",
                  len(errors), len(warnings), "deck_checks.json" if work_dir is not None else "the log")
    else:
        log.info("Deck checks passed: %d slides, %d warning(s)", len(slides), len(warnings))
    return report
