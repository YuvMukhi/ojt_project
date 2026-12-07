"""Production PPTX Engine (Create, Template Impersonate, Edit, Append) with Brand & Repair Gates.

Strictly adheres to the approved palette & typography verified by `core/pptx_brand.py`
and layout variety rules enforced by `core/pptx_quality.py`.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

# Approved palette matching core/pptx_brand.py APPROVED_HEX_COLORS
C_BLACK = RGBColor(0x00, 0x00, 0x00)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_GREEN = RGBColor(0x86, 0xBC, 0x25)
C_DARK_GREEN = RGBColor(0x04, 0x6A, 0x38)
C_BLUE = RGBColor(0x00, 0x7C, 0xB0)
C_TEAL = RGBColor(0x00, 0x97, 0xA9)
C_CHARCOAL = RGBColor(0x53, 0x56, 0x5A)
C_MUTED = RGBColor(0x75, 0x78, 0x7B)
C_SOFT_GREEN = RGBColor(0xE7, 0xF2, 0xD3)
C_SOFT_MINT = RGBColor(0xD9, 0xEF, 0xD4)
C_LIGHT_GRAY = RGBColor(0xD0, 0xD0, 0xCE)

FONT_NAME = "Calibri"
PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def _set_run_style(run, *, size: int = 12, bold: bool = False, color: RGBColor = C_CHARCOAL) -> None:
    run.font.name = FONT_NAME
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color


def _add_textbox(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    text: str,
    *,
    size: int = 12,
    bold: bool = False,
    color: RGBColor = C_CHARCOAL,
    align=PP_ALIGN.LEFT,
):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    _set_run_style(r, size=size, bold=bold, color=color)
    return tb


def _add_rect(slide, left: float, top: float, width: float, height: float, fill: RGBColor, line: RGBColor | None = None):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line is not None:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    else:
        shape.line.fill.background()
    return shape


def _add_footer(slide, section_name: str, slide_num: int) -> None:
    # Placed inside bottom 10% band (y >= 6.75 in on 7.5 in slide) to pass pptx_brand.find_missing_footers
    _add_rect(slide, 0.5, 6.82, 12.33, 0.015, C_LIGHT_GRAY)
    _add_textbox(
        slide, 0.5, 6.92, 6.5, 0.35,
        f"Confidential | {section_name}",
        size=9, color=C_MUTED,
    )
    _add_textbox(
        slide, 11.5, 6.92, 1.33, 0.35,
        str(slide_num),
        size=9, bold=True, color=C_CHARCOAL, align=PP_ALIGN.RIGHT,
    )


def _add_header(slide, title: str, takeaway: str) -> None:
    _add_rect(slide, 0.5, 0.38, 0.08, 0.55, C_GREEN)
    _add_textbox(slide, 0.72, 0.32, 11.9, 0.52, title[:85], size=24, bold=True, color=C_BLACK)
    _add_textbox(slide, 0.72, 0.88, 11.9, 0.45, takeaway[:160], size=12, color=C_CHARCOAL)


def _render_content_slide(slide, spec: dict[str, Any], slide_num: int) -> None:
    title = str(spec.get("title", "Overview"))
    takeaway = str(spec.get("takeaway", ""))
    points = [str(p) for p in (spec.get("key_points") or []) if str(p).strip()]
    diagram = str(spec.get("diagram_type", "card_row"))

    _add_header(slide, title, takeaway)

    if diagram == "card_row":
        cards = points[:4] or ["Key insight"]
        n = len(cards)
        gap = 0.25
        card_w = (12.33 - gap * (n - 1)) / n
        for i, pt in enumerate(cards):
            x = 0.5 + i * (card_w + gap)
            _add_rect(slide, x, 1.65, card_w, 4.75, C_WHITE, line=C_LIGHT_GRAY)
            _add_rect(slide, x, 1.65, card_w, 0.10, C_GREEN if i % 2 == 0 else C_BLUE)
            _add_textbox(slide, x + 0.2, 1.9, card_w - 0.4, 0.4, f"0{i+1}", size=20, bold=True, color=C_DARK_GREEN if i % 2 == 0 else C_BLUE)
            _add_textbox(slide, x + 0.2, 2.45, card_w - 0.4, 3.7, pt[:260], size=12, color=C_CHARCOAL)

    elif diagram == "two_column_compare":
        mid = max(1, len(points) // 2)
        left_pts = points[:mid]
        right_pts = points[mid:] or ["Additional strategic considerations"]
        for col_idx, (heading, pts, accent) in enumerate([
            ("Key Drivers & Findings", left_pts, C_DARK_GREEN),
            ("Implications & Actions", right_pts, C_BLUE),
        ]):
            x = 0.5 + col_idx * 6.3
            _add_rect(slide, x, 1.65, 6.03, 4.75, C_SOFT_GREEN if col_idx == 0 else C_WHITE, line=C_LIGHT_GRAY)
            _add_rect(slide, x, 1.65, 6.03, 0.45, accent)
            _add_textbox(slide, x + 0.2, 1.72, 5.6, 0.35, heading, size=13, bold=True, color=C_WHITE)
            body = "\n\n".join(f"• {p[:180]}" for p in pts[:5])
            _add_textbox(slide, x + 0.22, 2.28, 5.6, 3.95, body, size=12, color=C_CHARCOAL)

    elif diagram == "stat_callout":
        # Left big stat box + right supporting points
        _add_rect(slide, 0.5, 1.65, 4.2, 4.75, C_DARK_GREEN)
        stat_label = points[0][:90] if points else takeaway[:90]
        _add_textbox(slide, 0.8, 2.2, 3.6, 1.2, "KEY METRIC", size=11, bold=True, color=C_SOFT_GREEN)
        _add_textbox(slide, 0.8, 2.7, 3.6, 3.2, stat_label, size=20, bold=True, color=C_WHITE)
        rest = points[1:] or [takeaway]
        body = "\n\n".join(f"• {p[:200]}" for p in rest[:5])
        _add_rect(slide, 5.0, 1.65, 7.83, 4.75, C_WHITE, line=C_LIGHT_GRAY)
        _add_textbox(slide, 5.3, 1.95, 7.2, 4.2, body, size=13, color=C_CHARCOAL)

    elif diagram == "timeline_horizontal":
        steps = points[:4] or ["Phase 1", "Phase 2", "Phase 3"]
        n = len(steps)
        _add_rect(slide, 0.8, 2.45, 11.7, 0.06, C_BLUE)
        step_w = 12.1 / n
        for i, st in enumerate(steps):
            x = 0.6 + i * step_w
            _add_rect(slide, x + 0.1, 2.15, 0.65, 0.65, C_GREEN if i % 2 == 0 else C_BLUE)
            _add_textbox(slide, x + 0.1, 2.28, 0.65, 0.4, f"P{i+1}", size=13, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)
            _add_textbox(slide, x + 0.1, 3.05, step_w - 0.35, 3.2, st[:220], size=12, color=C_CHARCOAL)

    elif diagram == "tier_stack":
        tiers = points[:4] or ["Strategic Layer"]
        row_h = min(1.05, 4.5 / max(1, len(tiers)))
        for i, t in enumerate(tiers):
            y = 1.65 + i * (row_h + 0.15)
            accent = C_DARK_GREEN if i == 0 else (C_BLUE if i == 1 else C_TEAL)
            _add_rect(slide, 0.5, y, 1.8, row_h, accent)
            _add_textbox(slide, 0.6, y + 0.25, 1.6, 0.45, f"Tier {i+1}", size=13, bold=True, color=C_WHITE, align=PP_ALIGN.CENTER)
            _add_rect(slide, 2.35, y, 10.48, row_h, C_WHITE, line=C_LIGHT_GRAY)
            _add_textbox(slide, 2.55, y + 0.18, 10.1, row_h - 0.25, t[:220], size=12, color=C_CHARCOAL)

    else:
        # matrix_grid / icon_text_rows fallback
        items = points[:4] or [takeaway]
        for i, pt in enumerate(items):
            col = i % 2
            row = i // 2
            x = 0.5 + col * 6.3
            y = 1.65 + row * 2.45
            _add_rect(slide, x, y, 6.03, 2.2, C_WHITE, line=C_LIGHT_GRAY)
            _add_rect(slide, x, y, 0.12, 2.2, C_GREEN if i % 2 == 0 else C_TEAL)
            _add_textbox(slide, x + 0.28, y + 0.22, 5.55, 1.8, pt[:230], size=12, color=C_CHARCOAL)

    _add_footer(slide, title[:40], slide_num)


def build_branded_deck(plan: dict[str, Any], output_path: Path) -> Path:
    """Create a 16:9 brand-compliant PPTX deck from a validated slide plan."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    slides_spec = plan.get("slides", [])
    deck_title = str(plan.get("deck_title") or (slides_spec[0].get("title") if slides_spec else "Executive Presentation"))
    deck_subtitle = str(plan.get("deck_subtitle") or "Executive Summary & Strategic Review")

    # Slide 1: Cover slide (black dark corporate banner + green accent bar)
    cover = prs.slides.add_slide(blank)
    _add_rect(cover, 0, 0, 13.333, 7.5, C_BLACK)
    _add_rect(cover, 0.75, 1.65, 1.2, 0.10, C_GREEN)
    _add_textbox(cover, 0.75, 2.0, 11.5, 1.8, deck_title[:90], size=38, bold=True, color=C_WHITE)
    _add_textbox(cover, 0.75, 4.0, 10.5, 1.0, deck_subtitle[:160], size=16, color=C_LIGHT_GRAY)

    # Content slides
    slide_num = 2
    for spec in slides_spec:
        if spec.get("diagram_type") == "title_only":
            continue
        slide = prs.slides.add_slide(blank)
        _render_content_slide(slide, spec, slide_num)
        slide_num += 1

    # Final closing slide (skipped by pptx_brand footer check)
    closing = prs.slides.add_slide(blank)
    _add_rect(closing, 0, 0, 13.333, 7.5, C_BLACK)
    _add_rect(closing, 0.75, 2.75, 1.0, 0.10, C_GREEN)
    _add_textbox(closing, 0.75, 3.05, 11.0, 1.0, "Thank You", size=34, bold=True, color=C_WHITE)
    _add_textbox(
        closing, 0.75, 4.15, 10.5, 0.8,
        "Generated via Office Document Studio • Brand & Quality Validated",
        size=13, color=C_LIGHT_GRAY,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return output_path


def impersonate_template_pptx(
    template_path: Path,
    plan: dict[str, Any],
    output_path: Path,
) -> Path:
    """Populate an uploaded .pptx template while preserving its theme, master, and slide designs."""
    prs = Presentation(str(template_path))
    slides_spec = plan.get("slides", [])
    deck_title = str(plan.get("deck_title") or "Presentation")
    deck_subtitle = str(plan.get("deck_subtitle") or "")

    # Build lookup map for {{placeholder}} replacement as well as positional slide mapping
    placeholder_map: dict[str, str] = {
        "report_title": deck_title,
        "deck_title": deck_title,
        "title": deck_title,
        "report_subtitle": deck_subtitle,
        "subtitle": deck_subtitle,
    }
    for i, sp in enumerate(slides_spec, start=1):
        placeholder_map[f"section_{i}_title"] = str(sp.get("title", ""))
        placeholder_map[f"section_{i}_summary"] = "\n".join(f"• {p}" for p in (sp.get("key_points") or []))
        placeholder_map[f"slide_{i}_title"] = str(sp.get("title", ""))
        placeholder_map[f"slide_{i}_body"] = "\n".join(f"• {p}" for p in (sp.get("key_points") or []))

    # Slide 1: Update cover title & subtitle if present
    for idx, slide in enumerate(prs.slides):
        replaced_any_tag = False
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            txt = shape.text
            matches = PLACEHOLDER_RE.findall(txt)
            if matches:
                new_txt = txt
                for ph in matches:
                    val = placeholder_map.get(ph.lower(), placeholder_map.get(ph, deck_title))
                    new_txt = re.sub(r"\{\{\s*" + re.escape(ph) + r"\s*\}\}", val, new_txt)
                shape.text_frame.text = new_txt
                replaced_any_tag = True

        if not replaced_any_tag:
            if idx == 0:
                if slide.shapes.title:
                    slide.shapes.title.text = deck_title[:85]
                for ph in slide.placeholders:
                    if ph.placeholder_format.idx == 1 and deck_subtitle:
                        ph.text = deck_subtitle[:150]
            elif idx - 1 < len(slides_spec):
                sp = slides_spec[idx - 1]
                if slide.shapes.title:
                    slide.shapes.title.text = str(sp.get("title", ""))[:85]
                body_text = str(sp.get("takeaway", "")) + "\n" + "\n".join(
                    f"• {p}" for p in (sp.get("key_points") or [])[:5]
                )
                for ph in slide.placeholders:
                    if ph.placeholder_format.idx != 0:
                        ph.text = body_text.strip()
                        break

    # If plan has more slides than template, add using template's Title+Content layout
    existing_content_slots = max(0, len(prs.slides) - 1)
    if len(slides_spec) > existing_content_slots:
        layout_idx = 1 if len(prs.slide_layouts) > 1 else 0
        for sp in slides_spec[existing_content_slots:]:
            s = prs.slides.add_slide(prs.slide_layouts[layout_idx])
            if s.shapes.title:
                s.shapes.title.text = str(sp.get("title", ""))[:85]
            body_text = str(sp.get("takeaway", "")) + "\n" + "\n".join(
                f"• {p}" for p in (sp.get("key_points") or [])[:5]
            )
            for ph in s.placeholders:
                if ph.placeholder_format.idx != 0:
                    ph.text = body_text.strip()
                    break

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return output_path


def edit_existing_pptx(
    source_path: Path,
    edits: list[dict[str, Any]],
    new_slides: list[dict[str, Any]],
    output_path: Path,
) -> Path:
    """Update explicitly referenced slide numbers and append any unmatched new slides."""
    prs = Presentation(str(source_path))
    slides_list = list(prs.slides)

    for edit in edits:
        slide_num = int(edit.get("slide_number", 0))
        if 1 <= slide_num <= len(slides_list):
            slide = slides_list[slide_num - 1]
            if edit.get("title") and slide.shapes.title:
                slide.shapes.title.text = str(edit["title"])[:90]
            if edit.get("body_points"):
                body = "\n".join(f"• {p}" for p in edit["body_points"])
                updated = False
                for ph in slide.placeholders:
                    if ph.placeholder_format.idx != 0:
                        ph.text = body
                        updated = True
                        break
                if not updated:
                    for shape in slide.shapes:
                        if shape.has_text_frame and shape is not slide.shapes.title:
                            shape.text_frame.text = body
                            break

    blank = prs.slide_layouts[6] if len(prs.slide_layouts) > 6 else prs.slide_layouts[0]
    next_num = len(slides_list) + 1
    for sp in new_slides:
        slide = prs.slides.add_slide(blank)
        _render_content_slide(slide, sp, next_num)
        next_num += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    return output_path


def append_pptx_decks(base_path: Path, part_paths: list[Path], output_path: Path) -> Path:
    """Combine a base .pptx deck with one or more part .pptx decks without modifying inputs."""
    base_prs = Presentation(str(base_path))
    blank_layout = base_prs.slide_layouts[6] if len(base_prs.slide_layouts) > 6 else base_prs.slide_layouts[0]

    for part_path in part_paths:
        part_prs = Presentation(str(part_path))
        for src_slide in part_prs.slides:
            dst_slide = base_prs.slides.add_slide(blank_layout)
            for shape in src_slide.shapes:
                # Deep-copy non-media XML shapes cleanly (text, rectangles, tables, groups)
                if shape.shape_type == 13:  # PICTURE
                    try:
                        img_bytes = shape.image.blob
                        import io as _io
                        dst_slide.shapes.add_picture(
                            _io.BytesIO(img_bytes), shape.left, shape.top, shape.width, shape.height
                        )
                    except Exception:
                        continue
                else:
                    el = copy.deepcopy(shape.element)
                    dst_slide.shapes._spTree.insert_element_before(el, "p:extLst")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    base_prs.save(str(output_path))
    return output_path
