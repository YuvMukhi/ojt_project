# Purpose: Deterministic brand-compliance gate (colors, fonts, footer presence) for a
# generated Deloitte deck -- the only non-LLM check of input/brand_structure.md's rules.
# Flow: fixed allow-lists mirroring brand_structure.md -> scan each generated slide part
# (ppt/slides/slideN.xml only, via pptx_quality.slide_parts) for literal <a:srgbClr> and
# <a:latin> values -> flag anything outside the palette/fonts -> coarse bottom-band text
# sweep for a footer on non-title/non-closing slides.

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from app.doc_studio.core.pptx_quality import A_NS, P_NS, slide_parts

APPROVED_HEX_COLORS = {
    "86BC25", "00A3E0", "0097A9", "53565A", "75787B", "FFFFFF", "000000",
    "43B02A", "26890D", "046A38", "009A44",
    "007CB0", "005587", "0D8390",
    "E7F2D3", "D9EFD4", "CDE1D7", "CCEBDA", "D0D0CE",
}
APPROVED_FONTS = {"aptos", "calibri"}
DEFAULT_SLIDE_HEIGHT_EMU = 6_858_000  # 7.5in fallback if <p:sldSz> is missing
FOOTER_BAND_FRACTION = 0.90


# Read the presentation slide height for footer-band positioning.
# Fall back to the standard height when the package omits slide dimensions.
def _slide_height_emu(package: zipfile.ZipFile) -> int:
    presentation = ET.fromstring(package.read("ppt/presentation.xml"))
    size = presentation.find(f"{{{P_NS}}}sldSz")
    if size is None or not size.get("cy"):
        return DEFAULT_SLIDE_HEIGHT_EMU
    return int(size.get("cy"))


# Inspect generated slide XML for literal colors outside the approved palette.
# Return one violation record per unapproved RGB color occurrence.
def find_offbrand_colors(deck_path: Path) -> list[dict]:
    """Every literal <a:srgbClr val=HEX/> in generated slide XML outside the approved
    palette. Scheme-color references (<a:schemeClr>) and slideLayout/slideMaster parts
    are never inspected: those are pre-approved Deloitte template assets."""
    violations: list[dict] = []
    with zipfile.ZipFile(deck_path) as package:
        for number, part in enumerate(slide_parts(package), start=1):
            root = ET.fromstring(package.read(part))
            for color in root.iter(f"{{{A_NS}}}srgbClr"):
                hex_value = (color.get("val") or "").upper()
                if hex_value and hex_value not in APPROVED_HEX_COLORS:
                    violations.append({"slide": number, "hex": hex_value})
    return violations


# Inspect generated slide XML for explicit fonts outside the approved set.
# Return one violation record per non-theme, unapproved typeface occurrence.
def find_offbrand_fonts(deck_path: Path) -> list[dict]:
    """Every <a:latin typeface=.../> naming a font other than Aptos/Calibri. A blank
    typeface or one starting with '+' (e.g. '+mn-lt') inherits the theme font and is
    allowed."""
    violations: list[dict] = []
    with zipfile.ZipFile(deck_path) as package:
        for number, part in enumerate(slide_parts(package), start=1):
            root = ET.fromstring(package.read(part))
            for latin in root.iter(f"{{{A_NS}}}latin"):
                typeface = (latin.get("typeface") or "").strip()
                if not typeface or typeface.startswith("+"):
                    continue
                if typeface.casefold() not in APPROVED_FONTS:
                    violations.append({"slide": number, "typeface": typeface})
    return violations


# Determine whether a shape contains text positioned in the footer band.
# Ignore shapes without vertical positioning or nonempty footer-band text.
def _shape_has_footer_text(shape: ET.Element, footer_band_top: int) -> bool:
    offset = shape.find(f"{{{P_NS}}}spPr/{{{A_NS}}}xfrm/{{{A_NS}}}off")
    if offset is None or not offset.get("y"):
        return False
    if int(offset.get("y")) < footer_band_top:
        return False
    text = "".join(node.text or "" for node in shape.iter(f"{{{A_NS}}}t")).strip()
    return bool(text)


# Identify content slides that lack any nonempty, bottom-band footer text.
# Exclude configured opening and closing slides from the compliance check.
def find_missing_footers(deck_path: Path, *, skip_first: int = 1, skip_last: int = 1) -> list[int]:
    """1-based slide numbers, excluding the first `skip_first` and last `skip_last`
    slides (title / closing, per brand_structure.md secs 5 and 11), that have no shape
    with non-empty text anchored in the bottom footer band.

    This only catches "no footer at all" -- it does not verify the footer's three
    parts (copyright / section name / slide number) are present, correctly placed, or
    sized per brand_structure.md section 10, and it assumes slide 1 is the title slide
    and the last slide is the closing/disclaimer slide."""
    missing: list[int] = []
    with zipfile.ZipFile(deck_path) as package:
        parts = slide_parts(package)
        footer_band_top = int(_slide_height_emu(package) * FOOTER_BAND_FRACTION)
        last_index = len(parts) - skip_last
        for number, part in enumerate(parts, start=1):
            if number <= skip_first or number > last_index:
                continue
            root = ET.fromstring(package.read(part))
            shapes = root.iter(f"{{{P_NS}}}sp")
            if not any(_shape_has_footer_text(shape, footer_band_top) for shape in shapes):
                missing.append(number)
    return missing


# Enforce the configured color, font, and footer brand rules for a deck.
# Return a passed summary or raise a single error describing all violations.
def validate_deck_brand(deck_path: Path) -> dict:
    """Hard gate: raise ValueError if the final deck uses any color/font outside
    brand_structure.md's palette, or a standard content slide has no footer-band text
    at all. Returns a summary dict on success, mirroring validate_deck_content's shape."""
    color_violations = find_offbrand_colors(deck_path)
    font_violations = find_offbrand_fonts(deck_path)
    footer_violations = find_missing_footers(deck_path)

    problems: list[str] = []
    if color_violations:
        hexes = sorted({violation["hex"] for violation in color_violations})
        problems.append("off-brand colors: " + ", ".join(hexes))
    if font_violations:
        typefaces = sorted({violation["typeface"] for violation in font_violations})
        problems.append("off-brand fonts: " + ", ".join(typefaces))
    if footer_violations:
        slides = ", ".join(str(number) for number in footer_violations)
        problems.append(f"slides missing footer content: {slides}")
    if problems:
        raise ValueError("Deck fails brand compliance: " + "; ".join(problems))

    with zipfile.ZipFile(deck_path) as package:
        slides_checked = len(slide_parts(package))

    return {"status": "passed", "slides_checked": slides_checked}
