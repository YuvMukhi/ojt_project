"""Step 4: deterministic PPTX generation engine (python-pptx + lxml / raw OOXML).

  1. Clone every planned slide from the template in plan order (slide XML + relationships; charts,
     embedded workbooks, SmartArt and other owned parts are deep-copied; images/media are shared).
     A slide profiled as a layout fallback (no matching template slide existed) is instead created
     fresh from its bare slideLayout via clone_from_layout(). A constant-template design
     (SlideProfile.source_file set, see constant_library.py) is cloned from that other .pptx: its slide XML
     and every part it owns - images included, copied under new part names - go into this deck, on the user
     template layout chosen for it; its placeholders get explicit positions (bind_external_geometry) so the
     design keeps its own geometry instead of inheriting the new layout's, its text takes the user template's
     font faces and sizes (retype_constant_slide), and its footer / date / slide number become the user
     template's own (adopt_master_fields).
  2. Delete all original template slides (their notes, comments and unused parts are pruned on save).
  3. Fill text by shape id, copying the formatting of the chosen prototype paragraph (style_ref).
  4. Fill tables (rows cloned/removed), charts (replace_data), remove unused removable items.
  5. Clear any content shape the plan did not fill (no old text can leak): text is blanked, table
     cells are blanked; charts are deliberately left with their original data (see SKILL.md).
     On the cover slide (position 1), only the title/subtitle shapes are ever touched - every other
     shape is left byte-identical to the template (the title-slide exact-copy rule).
  6. Fill master / layout fields (presentation title, footer).
  The fixed closing slide (kind="closing") skips steps 3-5 entirely: it stays exactly as in the template.
  Image/photo placeholders are cls="fixed" (catalog.protect_image_placeholders) and are never touched.
"""

import copy
import re
from pathlib import Path

from lxml import etree

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.packuri import PackURI
from pptx.oxml.xmlchemy import OxmlElement

from deckgen.bodyregion import BODY_PT, SUB_BODY_PT
from deckgen.catalog import is_cover_editable
from deckgen.layout_guard import apply_paragraph_breaks, resolve_text_layout
from deckgen.log import get_logger
from deckgen.ooxml import NS, delete_slide
from deckgen.schemas import ParaFill, SlidePlan, TemplateProfile
from deckgen import fonts
from deckgen.ooxml import EMU_PER_PT
from deckgen.textfit import FitResult, fit_text

log = get_logger(__name__)

R_NS = "{%s}" % NS["r"]
A = "{%s}" % NS["a"]
MODERN_COMMENTS = "http://schemas.microsoft.com/office/2018/10/relationships/comments"
SKIP_RELS = {RT.SLIDE_LAYOUT, RT.NOTES_SLIDE, RT.COMMENTS, RT.SLIDE, MODERN_COMMENTS}
SHARE_RELS = {RT.IMAGE, RT.MEDIA, RT.VIDEO, RT.AUDIO}


# ======================================================================
# Slide cloning
# ======================================================================

class _PartAllocator:
    """Allocates unique partnames, including for parts that are not yet reachable in the package graph."""

    def __init__(self, package):
        self.package = package
        self.taken: set[str] = set()

    def next(self, partname: str) -> PackURI:
        tmpl = re.sub(r"\d+(\.\w+)$", r"%d\1", partname)
        if "%d" not in tmpl:
            tmpl = re.sub(r"(\.\w+)$", r"%d\1", partname)
        existing = {str(p.partname) for p in self.package.iter_parts()} | self.taken
        n = 1
        while tmpl % n in existing:
            n += 1
        self.taken.add(tmpl % n)
        return PackURI(tmpl % n)


def _shared(rel) -> bool:
    return rel.reltype in SHARE_RELS or rel.target_part.content_type.startswith(("image/", "video/", "audio/"))


def _rewrite_rids(root, mapping: dict[str, str], dropped: set[str]) -> None:
    """Remap relationships and remove invalid references to dropped relationships."""

    COMMENT_REL_TAG = (
        "{http://schemas.microsoft.com/office/powerpoint/2018/8/main}"
        "commentRel"
    )

    for element in list(root.iter()):
        for key, value in list(element.attrib.items()):
            if not key.startswith(R_NS):
                continue

            if value in dropped:
                # Modern PowerPoint comments:
                # A commentRel without its relationship is invalid.
                # Remove the reference element, not the entire extension list.
                if element.tag == COMMENT_REL_TAG:
                    parent = element.getparent()

                    if parent is not None:
                        parent.remove(element)

                        # Remove the now-empty p:ext container.
                        if (
                            len(parent) == 0
                            and parent.getparent() is not None
                            and parent.tag == f"{{{NS['p']}}}ext"
                        ):
                            ext_list = parent.getparent()
                            ext_list.remove(parent)

                            # Remove p:extLst only if it is empty.
                            if (
                                len(ext_list) == 0
                                and ext_list.getparent() is not None
                                and ext_list.tag == f"{{{NS['p']}}}extLst"
                            ):
                                ext_list.getparent().remove(ext_list)

                    break

                # Existing behavior for dropped hyperlinks.
                if element.tag in {
                    f"{A}hlinkClick",
                    f"{A}hlinkHover",
                    f"{A}hlinkMouseOver",
                }:
                    parent = element.getparent()
                    if parent is not None:
                        parent.remove(element)
                    break

                del element.attrib[key]

            elif value in mapping:
                element.set(key, mapping[value])


def _target(rel, alloc: _PartAllocator, memo: dict, media: dict | None):
    """Part a cloned relationship points to. Same presentation (media is None): images / media are shared,
    owned parts copied. Other presentation: images / media are copied once per build (`media` cache), owned
    parts (charts, embedded workbooks...) once per cloned slide (`memo`)."""
    if _shared(rel):
        if media is None:
            return rel.target_part
        if rel.target_part not in media:
            part = rel.target_part
            media[part] = type(part).load(alloc.next(str(part.partname)), part.content_type, alloc.package,
                                          part.blob)
        return media[rel.target_part]
    return _clone_part(rel.target_part, alloc, memo, media)


def _clone_part(part, alloc: _PartAllocator, memo: dict, media: dict | None = None):
    if part in memo:
        return memo[part]
    new = type(part).load(alloc.next(str(part.partname)), part.content_type, alloc.package, part.blob)
    memo[part] = new
    mapping: dict[str, str] = {}
    for rid, rel in list(part.rels.items()):
        if rel.is_external:
            mapping[rid] = new.relate_to(rel.target_ref, rel.reltype, is_external=True)
            continue
        target = _target(rel, alloc, memo, media)
        mapping[rid] = new.relate_to(target, rel.reltype)
    if hasattr(new, "_element"):
        _rewrite_rids(new._element, mapping, set())
    log.debug("Cloned part %s -> %s", part.partname, new.partname)
    return new


def clone_slide(prs, source, alloc: _PartAllocator, layout=None, media: dict | None = None):
    """Clone `source` into `prs`. For a slide of ANOTHER presentation pass `layout` (a layout of `prs` to place
    it on) and `media` (a dict shared across the build: each foreign image is copied into the deck once)."""
    new_slide = prs.slides.add_slide(layout if layout is not None else source.slide_layout)
    sld = new_slide._element
    # python-pptx caches slide.shapes on the existing spTree element, so the spTree element is kept and
    # refilled; every other part of the slide XML (background, transitions, timing, ...) is replaced.
    sp_tree = sld.cSld.spTree
    for child in list(sp_tree):
        sp_tree.remove(child)
    for child in source._element.cSld.spTree:
        sp_tree.append(copy.deepcopy(child))
    c_sld = sld.cSld
    for child in list(c_sld):
        if child is not sp_tree:
            c_sld.remove(child)
    before = True
    for child in source._element.cSld:
        if child.tag == sp_tree.tag:
            before = False
            continue
        (sp_tree.addprevious if before else c_sld.append)(copy.deepcopy(child))
    for key, value in source._element.cSld.attrib.items():
        c_sld.set(key, value)
    for child in list(sld):
        if child is not c_sld:
            sld.remove(child)
    for child in source._element:
        if child.tag != c_sld.tag:
            sld.append(copy.deepcopy(child))

    memo: dict = {}
    mapping: dict[str, str] = {}
    dropped: set[str] = set()
    for rid, rel in list(source.part.rels.items()):
        if rel.reltype in SKIP_RELS:
            dropped.add(rid)
            continue
        if rel.is_external:
            mapping[rid] = new_slide.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
            continue
        target = _target(rel, alloc, memo, media)
        mapping[rid] = new_slide.part.relate_to(target, rel.reltype)
    _rewrite_rids(sld, mapping, dropped)
    return new_slide


# ======================================================================
# Text / table / chart filling
# ======================================================================

def _shape_element(slide_el, shape_id: int):
    found = slide_el.xpath(f".//p:cNvPr[@id='{shape_id}']")
    return found[0].getparent().getparent() if found else None


_COLON_LEADIN_RE = re.compile(r"^([A-Z][\w\s\-/]{1,35}:)\s+(.+)$")


def _make_run(text: str, rpr_source, is_bold: bool | None = None, target_sz: int | None = None):
    run = OxmlElement("a:r")
    if rpr_source is not None:
        rpr = copy.deepcopy(rpr_source)
        rpr.tag = f"{A}rPr"
        rpr.attrib.pop("dirty", None)
        rpr.attrib.pop("err", None)
        # Never carry the prototype's hyperlink (or its link underline) into new text: a template sample
        # paragraph that was a link would otherwise turn every generated sentence into that old link.
        links = [c for c in rpr if c.tag in (f"{A}hlinkClick", f"{A}hlinkMouseOver")]
        for link in links:
            rpr.remove(link)
        if links:
            rpr.attrib.pop("u", None)
        if is_bold is not None:
            rpr.set("b", "1" if is_bold else "0")
        if target_sz is not None:
            rpr.set("sz", str(target_sz))
        run.append(rpr)
    else:
        rpr = OxmlElement("a:rPr")
        if is_bold is not None:
            rpr.set("b", "1" if is_bold else "0")
        if target_sz is not None:
            rpr.set("sz", str(target_sz))
        run.append(rpr)
    t = OxmlElement("a:t")
    t.text = text
    run.append(t)
    return run


def _set_paragraph_props(p, space_after: int | None = None, justify: bool = False,
                         line_spacing_pct: int | None = None) -> None:
    """Set DrawingML paragraph properties (algn='just', lnSpc, spcBef=0 + spcAft) respecting the
    CT_TextParagraphProperties child order (lnSpc, spcBef, spcAft, bu*, ...)."""
    pPr = p.find("a:pPr", NS)
    if pPr is None:
        pPr = OxmlElement("a:pPr")
        p.insert(0, pPr)

    if justify:
        pPr.set("algn", "just")

    if line_spacing_pct is not None:
        lnSpc = pPr.find("a:lnSpc", NS)
        if lnSpc is None:
            lnSpc = OxmlElement("a:lnSpc")
            pPr.insert(0, lnSpc)
        for child in list(lnSpc):
            lnSpc.remove(child)
        spcPct = OxmlElement("a:spcPct")
        spcPct.set("val", str(line_spacing_pct))
        lnSpc.append(spcPct)

    if space_after is not None:
        # The fit owns the paragraph spacing: no template / inherited space-before on top of the measured
        # space-after (unmeasured space-before pushed body text into the text below it).
        spcBef = pPr.find("a:spcBef", NS)
        if spcBef is None:
            spcBef = OxmlElement("a:spcBef")
            lnSpc = pPr.find("a:lnSpc", NS)
            if lnSpc is not None:
                lnSpc.addnext(spcBef)
            else:
                pPr.insert(0, spcBef)
        for child in list(spcBef):
            spcBef.remove(child)
        spcBefPts = OxmlElement("a:spcPts")
        spcBefPts.set("val", "0")
        spcBef.append(spcBefPts)

        spcAft = pPr.find("a:spcAft", NS)
        if spcAft is None:
            spcAft = OxmlElement("a:spcAft")
            insert_idx = 0
            for i, child in enumerate(list(pPr)):
                if child.tag in (f"{A}lnSpc", f"{A}spcBef"):
                    insert_idx = i + 1
                else:
                    break
            pPr.insert(insert_idx, spcAft)
        for child in list(spcAft):
            spcAft.remove(child)
        spcPts = OxmlElement("a:spcPts")
        spcPts.set("val", str(space_after))
        spcAft.append(spcPts)


def _build_paragraph(proto, text: str, target_sz: int | None = None, space_after: int | None = None,
                     justify: bool = False, line_spacing_pct: int | None = None):
    p = copy.deepcopy(proto)
    first_rpr = p.find("a:r/a:rPr", NS)
    end_rpr = p.find("a:endParaRPr", NS)
    rpr_source = first_rpr if first_rpr is not None else end_rpr
    for child in list(p):
        if child.tag in {f"{A}r", f"{A}br", f"{A}fld"}:
            p.remove(child)

    if justify or space_after is not None or line_spacing_pct is not None:
        _set_paragraph_props(p, space_after=space_after, justify=justify, line_spacing_pct=line_spacing_pct)

    if end_rpr is not None and target_sz is not None:
        end_rpr.set("sz", str(target_sz))

    cleaned_text = " ".join(text.split())
    runs = []

    if "**" in cleaned_text:
        parts = re.split(r"(\*\*.*?\*\*)", cleaned_text)
        for part in parts:
            if not part:
                continue
            if part.startswith("**") and part.endswith("**") and len(part) >= 4:
                runs.append(_make_run(part[2:-2], rpr_source, is_bold=True, target_sz=target_sz))
            else:
                runs.append(_make_run(part.replace("**", ""), rpr_source, target_sz=target_sz))
    else:
        colon_m = _COLON_LEADIN_RE.match(cleaned_text)
        if colon_m:
            lead_in = colon_m.group(1).strip() + " "
            rest = colon_m.group(2).lstrip()
            runs.append(_make_run(lead_in, rpr_source, is_bold=True, target_sz=target_sz))
            if rest:
                runs.append(_make_run(rest, rpr_source, is_bold=False, target_sz=target_sz))
        elif cleaned_text:
            runs.append(_make_run(cleaned_text, rpr_source, target_sz=target_sz))

    if end_rpr is not None:
        for r in runs:
            end_rpr.addprevious(r)
    else:
        for r in runs:
            p.append(r)
    return p


def _drop_autofit_scale(tx_body) -> None:
    """Explicit, fitted sizes are written; a stale normAutofit fontScale/lnSpcReduction from the template
    would shrink them a second time, so remove those two attributes (PowerPoint recomputes on edit)."""
    norm = tx_body.find("a:bodyPr/a:normAutofit", NS)
    if norm is not None:
        norm.attrib.pop("fontScale", None)
        norm.attrib.pop("lnSpcReduction", None)


def fill_text_body(tx_body, paragraphs: list[ParaFill], fit: FitResult | None = None) -> None:
    """Replace the text of a txBody.

    fit=None  -> keep the template formatting exactly (tables, master fields, clearing a shape, or a
                 shape whose box could not be measured); only bold lead-ins are applied.
    fit given -> use the fitted plan from deckgen.textfit: per-paragraph size, line/paragraph spacing,
                 justification (body text) and, if the text had to be shortened, the shortened text.
                 This guarantees the text stays inside its own box (no overlap with neighbours).
    """
    originals = tx_body.findall("a:p", NS)
    if not originals:
        tx_body.append(OxmlElement("a:p"))
        originals = tx_body.findall("a:p", NS)

    texts = [p.text for p in paragraphs]
    refs = [p.style_ref for p in paragraphs]
    if fit is not None:
        texts = fit.texts
        refs = refs[:len(texts)]
        if fit.sizes_pt is not None:
            _drop_autofit_scale(tx_body)

    built = []
    for i, (text, ref) in enumerate(zip(texts, refs)):
        target_sz = None
        space_after = line_pct = None
        justify = False
        if fit is not None:
            if fit.sizes_pt is not None:
                target_sz = int(round(fit.sizes_pt[min(i, len(fit.sizes_pt) - 1)] * 100))
            if fit.space_after_pt is not None:
                space_after = int(round(fit.space_after_pt * 100))
            line_pct = fit.line_spacing_pct
            justify = fit.justify
        built.append(_build_paragraph(originals[min(ref, len(originals) - 1)], text, target_sz=target_sz,
                                      space_after=space_after, justify=justify, line_spacing_pct=line_pct))
    if not built:
        built = [_build_paragraph(originals[0], "")]

    anchor = originals[0]
    for p in built:
        anchor.addprevious(p)
    for p in originals:
        tx_body.remove(p)


def _text_body(shape_el):
    return shape_el.find("p:txBody", NS)


def fill_table(frame_el, rows: list[list[str]]) -> None:
    tbl = frame_el.find(".//a:tbl", NS)
    trs = tbl.findall("a:tr", NS)
    for i, values in enumerate(rows):
        if i < len(trs):
            tr = trs[i]
        else:
            tr = copy.deepcopy(trs[-1])
            tbl.append(tr)
        for tc, value in zip(tr.findall("a:tc", NS), values):
            fill_text_body(tc.find("a:txBody", NS), [ParaFill(text=value, style_ref=0)])
    for tr in tbl.findall("a:tr", NS)[max(1, len(rows)):]:
        tbl.remove(tr)


def _find_shape(shapes, shape_id: int):
    for shape in shapes:
        if shape.shape_id == shape_id:
            return shape
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            found = _find_shape(shape.shapes, shape_id)
            if found is not None:
                return found
    return None


def fill_chart(slide, shape_id: int, categories: list[str], series) -> None:
    chart = _find_shape(slide.shapes, shape_id).chart
    data = CategoryChartData()
    data.categories = categories
    for s in series:
        data.add_series(s.name, s.values)
    chart.replace_data(data)


def _resolve_layout(prs, layout_part: str):
    """Find the SlideLayout whose own OPC partname matches layout_part (used for the bounded
    layout-fallback: a slide synthesized directly from an otherwise-unused slideLayout)."""
    for master in prs.slide_masters:
        for layout in master.slide_layouts:
            if str(layout.part.partname) == layout_part:
                return layout
    raise KeyError(f"slideLayout not found: {layout_part}")


def clone_from_layout(prs, layout):
    """Create a fresh slide from a bare slideLayout (python-pptx clones its placeholders).

    A freshly cloned placeholder is a bare <p:sp> with no <p:txBody> until python-pptx's lazy
    text_frame getter creates one; the fill path below operates on raw lxml, so every placeholder
    must be touched once here to materialize its txBody before any fill_text_body() call.
    """
    new_slide = prs.slides.add_slide(layout)
    for placeholder in new_slide.placeholders:
        if placeholder.has_text_frame:
            _ = placeholder.text_frame.paragraphs
    return new_slide


def bind_external_geometry(sld, slide_profile) -> None:
    """A constant-template slide now sits on a layout of the user template. Its placeholders that inherited
    their position from their OWN layout get that position written explicitly (from the profile, measured on
    the constant template), so the design keeps its geometry instead of jumping to the new layout's boxes."""
    boxes = {s.shape_id: s.bbox for s in slide_profile.shapes if not s.group_path}
    sp_tree = sld.find("p:cSld/p:spTree", NS)
    fixed = []
    for el in sp_tree:
        if el.find("./*/p:nvPr/p:ph", NS) is None:
            continue
        ids = el.xpath("./*/p:cNvPr/@id")
        box = boxes.get(int(ids[0])) if ids else None
        if box is None:
            continue
        if el.tag == f"{{{NS['p']}}}graphicFrame":
            if el.find("p:xfrm", NS) is None:
                xfrm = etree.SubElement(el, f"{{{NS['p']}}}xfrm")
                el.find("p:nvGraphicFramePr", NS).addnext(xfrm)
                etree.SubElement(xfrm, f"{A}off", x=str(box.x), y=str(box.y))
                etree.SubElement(xfrm, f"{A}ext", cx=str(box.w), cy=str(box.h))
                fixed.append(int(ids[0]))
            continue
        sp_pr = el.find("p:spPr", NS)
        if sp_pr is None or sp_pr.find("a:xfrm", NS) is not None:
            continue
        xfrm = etree.Element(f"{A}xfrm")
        etree.SubElement(xfrm, f"{A}off", x=str(box.x), y=str(box.y))
        etree.SubElement(xfrm, f"{A}ext", cx=str(box.w), cy=str(box.h))
        sp_pr.insert(0, xfrm)
        fixed.append(int(ids[0]))
    if fixed:
        log.debug("Constant design %s: explicit geometry for placeholders %s", slide_profile.index, fixed)


# rPr children that must come AFTER a:latin (CT_TextCharacterProperties sequence)
_AFTER_LATIN = {f"{A}{t}" for t in ("ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst")}
_MASTER_FIELD_PH = {"ftr", "dt", "sldNum"}


def _typeface_ref(face: str, theme_fonts: dict[str, str], prefer_major: bool) -> str:
    """The theme reference (+mj-lt / +mn-lt) when the face IS the template's theme font - so the text follows
    the template's theme like its own slides do - else the face name itself."""
    major, minor = theme_fonts.get("major"), theme_fonts.get("minor")
    if face == major and (prefer_major or face != minor):
        return "+mj-lt"
    if face == minor:
        return "+mn-lt"
    return face


def _set_run_font(rpr, typeface: str | None, size_pt: float | None = None, scale: float | None = None) -> None:
    if size_pt is not None:
        rpr.set("sz", str(int(round(size_pt * 100))))
    elif scale is not None and rpr.get("sz"):
        rpr.set("sz", str(max(600, int(round(int(rpr.get("sz")) * scale / 50)) * 50)))
    if not typeface:
        return
    latin = rpr.find("a:latin", NS)
    if latin is None:
        latin = etree.Element(f"{A}latin")
        after = next((c for c in rpr if c.tag in _AFTER_LATIN), None)
        if after is not None:
            after.addprevious(latin)
        else:
            rpr.append(latin)
    for key in list(latin.attrib):
        del latin.attrib[key]
    latin.set("typeface", typeface)


def _run_props(p) -> list:
    """Every run-property element of a paragraph (runs, fields, end-of-paragraph); a run without one gets one
    (rPr is the first child of both a:r and a:fld)."""
    props = []
    for run in p.findall("a:r", NS) + p.findall("a:fld", NS):
        rpr = run.find("a:rPr", NS)
        if rpr is None:
            rpr = etree.Element(f"{A}rPr")
            run.insert(0, rpr)
        props.append(rpr)
    end = p.find("a:endParaRPr", NS)
    if end is not None:
        props.append(end)
    return props


def retype_constant_slide(sld, slide_profile, theme_fonts: dict[str, str]) -> None:
    """A constant-template design takes the USER template's typography (see constant_library._retype): every
    paragraph of every profiled text shape gets the face and size stored in its ParagraphProto, written
    explicitly on its runs, so neither the constant deck's own sizes nor what the new layout passes down can make
    it look different from the template's own slides. Text written into it later copies these run properties
    (style_ref prototypes). Tables take the template's body face, their explicit sizes scaled."""
    for shape in slide_profile.shapes:
        if not shape.paragraphs or shape.generated:
            continue
        el = _shape_element(sld, shape.shape_id)
        tx_body = _text_body(el) if el is not None else None
        if tx_body is None:
            continue
        prefer_major = shape.role == "title" or shape.placeholder_type in ("TITLE", "CENTER_TITLE")
        for i, p in enumerate(tx_body.findall("a:p", NS)):
            proto = shape.paragraphs[min(i, len(shape.paragraphs) - 1)]
            face = _typeface_ref(proto.font_name, theme_fonts, prefer_major)
            for rpr in _run_props(p):
                _set_run_font(rpr, face, size_pt=proto.font_size_pt)
    body_face = _typeface_ref(slide_profile.retype_body_font, theme_fonts, False) \
        if slide_profile.retype_body_font else None
    for tbl in sld.iter(f"{A}tbl"):
        for p in tbl.iter(f"{A}p"):
            for rpr in _run_props(p):
                _set_run_font(rpr, body_face, scale=slide_profile.retype_table_scale)


def adopt_master_fields(sld, reference_slide, layout) -> None:
    """Footer / date / slide-number placeholders of a constant design are replaced by those of the user template
    slide `reference_slide` (same text, same look as every other slide of the deck). When the reference sits on
    another layout, the copied placeholders get explicit positions so they land where the reference shows them."""
    sp_tree = sld.find("p:cSld/p:spTree", NS)
    for el in list(sp_tree):
        ph = el.find("./*/p:nvPr/p:ph", NS)
        if ph is not None and ph.get("type") in _MASTER_FIELD_PH:
            sp_tree.remove(el)
    if reference_slide is None:
        return
    used = {int(x) for x in sld.xpath(".//p:cNvPr/@id") if str(x).isdigit()}
    same_layout = reference_slide.slide_layout.part.partname == layout.part.partname
    for shape in reference_slide.placeholders:
        ph = shape._element.find("./*/p:nvPr/p:ph", NS)
        if ph is None or ph.get("type") not in _MASTER_FIELD_PH:
            continue
        el = copy.deepcopy(shape._element)
        if any(key.startswith(R_NS) for node in el.iter() for key in node.attrib):
            continue                                   # a field with its own relationships is not transplanted
        c_nv_pr = el.find("./*/p:cNvPr", NS)
        if int(c_nv_pr.get("id")) in used:
            c_nv_pr.set("id", str(max(used) + 1))
        used.add(int(c_nv_pr.get("id")))
        sp_pr = el.find("p:spPr", NS)
        if not same_layout and sp_pr is not None and sp_pr.find("a:xfrm", NS) is None and shape.width:
            xfrm = etree.Element(f"{A}xfrm")
            etree.SubElement(xfrm, f"{A}off", x=str(shape.left), y=str(shape.top))
            etree.SubElement(xfrm, f"{A}ext", cx=str(shape.width), cy=str(shape.height))
            sp_pr.insert(0, xfrm)
        sp_tree.append(el)


def materialise_generated_shapes(sld, slide_profile) -> None:
    """Create the body text box(es) bodyregion.add_body_regions() added to a title-only design. The box gets
    two paragraph prototypes (bullet level 0 at BODY_PT, sub-bullet level 1 at SUB_BODY_PT) in the theme's
    body font and text colour, so fill_text_body() can copy them exactly like a template paragraph."""
    sp_tree = sld.find("p:cSld/p:spTree", NS)
    used = {int(x) for x in sld.xpath(".//p:cNvPr/@id") if str(x).isdigit()}
    for shape in slide_profile.shapes:
        if not shape.generated:
            continue
        if shape.shape_id in used:
            log.error("Generated body id %d already used on template slide %d - body area skipped",
                      shape.shape_id, slide_profile.index)
            continue
        b = shape.bbox
        p_ns, a_ns = NS["p"], NS["a"]
        xml = (
            f'<p:sp xmlns:p="{p_ns}" xmlns:a="{a_ns}">'
            f'<p:nvSpPr><p:cNvPr id="{shape.shape_id}" name="{shape.name}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{b.x}" y="{b.y}"/><a:ext cx="{b.w}" cy="{b.h}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square" lIns="91440" tIns="45720" rIns="91440" bIns="45720" anchor="t">'
            f'<a:noAutofit/></a:bodyPr><a:lstStyle/>'
            + "".join(
                f'<a:p><a:pPr marL="{mar}" indent="-{ind}" lvl="{lvl}"><a:spcAft><a:spcPts val="600"/></a:spcAft>'
                f'<a:buFont typeface="Arial"/><a:buChar char="{char}"/></a:pPr>'
                f'<a:endParaRPr lang="en-US" sz="{int(size * 100)}" b="0" dirty="0">'
                f'<a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/></a:endParaRPr></a:p>'
                for lvl, mar, ind, char, size in ((0, 228600, 228600, "\u2022", BODY_PT),
                                                  (1, 457200, 228600, "\u2013", SUB_BODY_PT)))
            + '</p:txBody></p:sp>'
        )
        sp_tree.append(etree.fromstring(xml))


# ======================================================================
# Fitting (no overlap) + consistent sizes across columns/cards
# ======================================================================

def _plan_fits(text_fills, shape_by_id: dict, position: int) -> dict[int, FitResult]:
    """Fit every text fill into its own box, then give sibling shapes (the same role in the repeated
    columns/cards of one design) the SAME font size - the smallest any of them needed - so a 4-column
    slide never shows 4 different text sizes."""
    fits: dict[int, FitResult] = {}
    for tf in text_fills:
        shape = shape_by_id.get(tf.shape_id)
        fit = fit_text(shape, [p.text for p in tf.paragraphs], [p.style_ref for p in tf.paragraphs])
        if fit is not None:
            fits[tf.shape_id] = fit

    groups: dict[tuple, list[int]] = {}
    for shape_id, fit in fits.items():
        shape = shape_by_id[shape_id]
        if shape.item_index is None or fit.sizes_pt is None:
            continue
        groups.setdefault((shape.role, fit.headline), []).append(shape_id)
    for key, ids in groups.items():
        if len(ids) < 2:
            continue
        floor = min(fits[i].scale for i in ids)
        tight = max(fits[i].spacing_index for i in ids)
        for shape_id in ids:
            if fits[shape_id].scale - floor > 1e-6 or fits[shape_id].spacing_index != tight:
                tf = next(t for t in text_fills if t.shape_id == shape_id)
                refit = fit_text(shape_by_id[shape_id], fits[shape_id].texts,
                                 [p.style_ref for p in tf.paragraphs][:len(fits[shape_id].texts)], max_scale=floor,
                                 min_spacing_index=tight)
                if refit is not None:
                    refit.shortened = refit.shortened or fits[shape_id].shortened
                    fits[shape_id] = refit
        log.info("Pos %d: harmonised %d sibling '%s' shapes to %.1fpt", position, len(ids), key[0],
                 (fits[ids[0]].sizes_pt or [0])[0])

    # One body text size per slide: every body / bullet box on the slide gets the smallest size any of them
    # needed (a slide never shows its body text at 14pt in one box and 10pt in the next).
    body = [i for i, f in fits.items() if not f.headline and f.sizes_pt
            and shape_by_id[i].role in ("body", "bullets")]
    if len(body) > 1:
        main_pt = {i: max(fits[i].sizes_pt) for i in body}
        floor_pt = min(main_pt.values())
        for shape_id in body:
            if main_pt[shape_id] - floor_pt < 0.25:
                continue
            shape = shape_by_id[shape_id]
            dom_pt = max(1.0, max(shape.paragraphs, key=lambda p: len(p.text)).font_size_pt)
            tf = next(t for t in text_fills if t.shape_id == shape_id)
            refit = fit_text(shape, fits[shape_id].texts, [p.style_ref for p in tf.paragraphs][:len(fits[shape_id].texts)],
                             max_scale=floor_pt / dom_pt, min_spacing_index=fits[shape_id].spacing_index)
            if refit is not None:
                refit.shortened = refit.shortened or fits[shape_id].shortened
                fits[shape_id] = refit
        log.info("Pos %d: body text of %d boxes set to one size (%.1fpt)", position, len(body), floor_pt)

    for shape_id, fit in fits.items():
        if fit.shortened:
            log.warning("Pos %d: shape #%d text shortened to avoid overflow/overlap", position, shape_id)
    return fits


# ======================================================================
# Subsection cover (section divider) title: whole name, centred where the designer put it
# ======================================================================

SECTION_TITLE_MIN_SCALE = 0.7      # shrink a long section name at most to 70% of the design size
SECTION_TITLE_MAX_LINES = 2


def _measure(text: str, proto, size: float) -> float:
    try:
        return fonts.text_width_pt(text, proto.font_name, size, proto.bold, proto.italic)
    except Exception:                              # font lookup failed -> rough estimate
        return len(text) * size * 0.55


def _layout_section_title(sld, shape, text: str, all_shapes: list, slide_w: int, slide_h: int):
    """Template divider title boxes are usually one-line boxes sized to their OLD text ("Assumptions" fits
    ~12 characters). Writing a longer section name into them would shrink it to nothing or cut it.

    Instead, like PowerPoint's own "resize shape to fit text", the box is re-sized around its design centre:
      1. one line at the design size, as wide as needed - limited to the room the design gives it
         (symmetric around the centre, never past the slide margins or into other text on the same band);
      2. else one line, font reduced down to SECTION_TITLE_MIN_SCALE;
      3. else two lines (wrapped) at the largest size that fits, still centred vertically on the design.
    Returns a FitResult for fill_text_body, or None when the box cannot be re-laid (grouped / inherited
    geometry) - then the normal fitting applies."""
    if shape.group_path or shape.capacity is None or not shape.paragraphs or not text.strip():
        return None
    el = _shape_element(sld, shape.shape_id)
    xfrm = el.find("p:spPr/a:xfrm", NS) if el is not None else None
    if xfrm is None or xfrm.find("a:off", NS) is None or xfrm.find("a:ext", NS) is None:
        return None
    if round(shape.rotation) % 180 == 90:
        return None
    proto = shape.paragraphs[0]
    size0 = shape.capacity.font_size_pt or proto.font_size_pt
    b = shape.bbox
    inset_pt = max(0.0, b.w / EMU_PER_PT - shape.capacity.usable_width_pt)
    v_inset_pt = shape.capacity.vertical_insets_pt
    cx, cy = b.x + b.w / 2, b.y + b.h / 2

    # room: symmetric around the design centre, inside 2% slide margins, clear of other text on this band
    margin = 0.02 * slide_w
    left_room, right_room = cx - margin, slide_w - margin - cx
    for other in all_shapes:
        if other.shape_id == shape.shape_id or not (other.text or "").strip():
            continue
        o = other.bbox
        if o.y >= b.y + b.h or o.y + o.h <= b.y:     # not on the same horizontal band
            continue
        if o.x + o.w <= cx:
            left_room = min(left_room, cx - (o.x + o.w) - 0.01 * slide_w)
        elif o.x >= cx:
            right_room = min(right_room, o.x - cx - 0.01 * slide_w)
    max_w = max(b.w, 2 * max(0.0, min(left_room, right_room)))
    avail_pt = max_w / EMU_PER_PT - inset_pt

    plain = " ".join(text.split())
    steps = [size0 - 0.5 * i for i in range(int(size0 * (1 - SECTION_TITLE_MIN_SCALE) / 0.5) + 1)]
    size, lines = None, 1
    for sz in steps:                                   # one line, as large as possible
        if _measure(plain, proto, sz) <= avail_pt * 0.97:
            size = sz
            break
    if size is None:                                   # two lines, centred
        for sz in steps:
            if len(fonts.wrap_lines(plain, proto.font_name, sz, avail_pt * 0.97, proto.bold, proto.italic)) \
                    <= SECTION_TITLE_MAX_LINES:
                size, lines = sz, SECTION_TITLE_MAX_LINES
                break
    if size is None:                                   # extremely long: smallest size, as many lines as needed
        size = steps[-1]
        lines = len(fonts.wrap_lines(plain, proto.font_name, size, avail_pt * 0.97, proto.bold, proto.italic))

    if lines == 1:
        new_w = min(max_w, (_measure(plain, proto, size) + inset_pt + 6) * EMU_PER_PT)
        new_w = max(new_w, min(b.w, max_w))           # never narrower than the design box
    else:
        new_w = max_w
    line_h = shape.capacity.line_height_pt / max(0.1, shape.capacity.font_size_pt) * size
    new_h = max(b.h, (lines * line_h + v_inset_pt) * EMU_PER_PT)
    new_x = max(0, int(cx - new_w / 2))
    new_y = max(0, min(int(cy - new_h / 2), slide_h - int(new_h)))

    # bbox is absolute; for a top-level shape that equals its own xfrm
    xfrm.find("a:off", NS).set("x", str(new_x))
    xfrm.find("a:off", NS).set("y", str(new_y))
    xfrm.find("a:ext", NS).set("cx", str(int(new_w)))
    xfrm.find("a:ext", NS).set("cy", str(int(new_h)))
    body_pr = el.find("p:txBody/a:bodyPr", NS)
    if body_pr is not None:
        body_pr.set("wrap", "square" if lines > 1 else "none")
    log.info("Section title #%d %r: %.1fpt, %d line(s), box %.0f%% wide (design %.0f%%)", shape.shape_id, plain,
             size, lines, 100 * new_w / slide_w, 100 * b.w / slide_w)
    return FitResult(texts=[plain], sizes_pt=[size] if abs(size - proto.font_size_pt) > 1e-6 else None,
                     line_spacing_pct=None, space_after_pt=None, justify=False, headline=True,
                     scale=size / max(0.1, proto.font_size_pt))


# ======================================================================
# Build
# ======================================================================

def build_deck(template_path: Path, profile: TemplateProfile, plan: SlidePlan, out_path: Path) -> Path:
    log.info("Building deck from %s with %d planned slides", template_path.name, len(plan.slides))
    prs = Presentation(str(template_path))
    originals = list(prs.slides)
    by_index = {s.index: s for s in profile.slides}
    alloc = _PartAllocator(prs.part.package)
    external: dict[str, object] = {}          # constant-template .pptx files, opened once per build
    media: dict = {}                           # their images, copied into this deck once

    # 1. clone in plan order
    clones = []
    for planned in plan.slides:
        source_profile = by_index[planned.template_slide_index]
        if source_profile.source_file:
            if source_profile.source_file not in external:
                external[source_profile.source_file] = Presentation(source_profile.source_file)
            source = list(external[source_profile.source_file].slides)[source_profile.source_index - 1]
            layout = _resolve_layout(prs, source_profile.layout_part)
            clone = clone_slide(prs, source, alloc, layout=layout, media=media)
            bind_external_geometry(clone._element, source_profile)
            retype_constant_slide(clone._element, source_profile, profile.theme_fonts)
            reference = originals[source_profile.master_fields_from - 1] \
                if source_profile.master_fields_from and source_profile.master_fields_from <= len(originals) else None
            adopt_master_fields(clone._element, reference, layout)
            clones.append(clone)
            log.info("Pos %d <- constant template slide %d (%s) on layout '%s'", planned.position,
                     source_profile.source_index, Path(source_profile.source_file).name, source_profile.layout_name)
        elif source_profile.is_synthetic_layout:
            layout = _resolve_layout(prs, source_profile.layout_part)
            clones.append(clone_from_layout(prs, layout))
            log.info("Pos %d <- layout fallback '%s'", planned.position, source_profile.layout_part)
        else:
            source = originals[planned.template_slide_index - 1]
            clones.append(clone_slide(prs, source, alloc))
            log.info("Pos %d <- template slide %d", planned.position, planned.template_slide_index)

    # 2. delete all template slides
    for slide in originals:
        delete_slide(prs, slide)
    log.info("Removed %d template slides; deck now has %d slides", len(originals), len(prs.slides))

    # 3-5. fill
    for planned, slide in zip(plan.slides, clones):
        slide_profile = by_index[planned.template_slide_index]
        sld = slide._element
        fill = planned.fill
        filled: set[int] = set()
        if planned.kind == "closing":
            # The template's last slide: copied as-is, nothing filled, cleared or annotated.
            log.info("Pos %d: template's last slide %d kept unchanged as the final slide", planned.position,
                     planned.template_slide_index)
            continue
        materialise_generated_shapes(sld, slide_profile)

        shape_by_id = {s.shape_id: s for s in slide_profile.shapes}
        fits = _plan_fits(fill.text_fills, shape_by_id, planned.position)
        # Exact-copy rule applies to a genuine template cover only. A stand-in cover is a repurposed
        # design, so its leftover text must be cleared by the loop below, not preserved.
        is_cover = planned.position == 1 and not profile.cover_inferred
        breaks = {}
        if planned.kind != "section":
            # template text that stays on the slide (labels, image-slot text, untouched cover text)
            kept = {s.shape_id for s in slide_profile.shapes
                    if s.shape_id not in fill.remove_shape_ids
                    and (s.cls != "content" or (is_cover and not is_cover_editable(s)))}
            fits, breaks = resolve_text_layout(sld, slide, slide_profile, fill.text_fills, fits, _plan_fits, kept,
                                               planned.position)
        if planned.kind == "section":
            title_ids = {s.shape_id for s in slide_profile.shapes if s.role == "title"}
            for tf in fill.text_fills:
                if tf.shape_id in title_ids:
                    laid = _layout_section_title(sld, shape_by_id[tf.shape_id], " ".join(p.text for p in tf.paragraphs),
                                                 slide_profile.shapes, profile.slide_width_emu, profile.slide_height_emu)
                    if laid is not None:
                        fits[tf.shape_id] = laid
        for tf in fill.text_fills:
            fill_text_body(_text_body(_shape_element(sld, tf.shape_id)), tf.paragraphs, fits.get(tf.shape_id))
            filled.add(tf.shape_id)
        apply_paragraph_breaks(sld, breaks)
        for tb in fill.table_fills:
            fill_table(_shape_element(sld, tb.shape_id), tb.rows)
            filled.add(tb.shape_id)
        for cf in fill.chart_fills:
            fill_chart(slide, cf.shape_id, cf.categories, cf.series)
            filled.add(cf.shape_id)
        for shape_id in fill.remove_shape_ids:
            element = _shape_element(sld, shape_id)
            element.getparent().remove(element)
            filled.add(shape_id)
        if fill.remove_shape_ids:
            log.info("Pos %d: removed unused item shapes %s", planned.position, fill.remove_shape_ids)

        for shape in slide_profile.shapes:
            if shape.cls != "content" or shape.shape_id in filled:
                continue
            if is_cover and not is_cover_editable(shape):
                # Title-slide exact-copy rule: every other shape on the cover slide is left
                # byte-identical to the template - neither filled nor cleared.
                continue
            if shape.table is not None:
                blank_rows = [[""] * shape.table.cols for _ in range(shape.table.rows)]
                fill_table(_shape_element(sld, shape.shape_id), blank_rows)
                log.warning("Pos %d: blanked unfilled content table #%d", planned.position, shape.shape_id)
            elif shape.paragraphs:
                fill_text_body(_text_body(_shape_element(sld, shape.shape_id)), [ParaFill(text="", style_ref=0)])
                log.warning("Pos %d: cleared unfilled content shape #%d (old text: %r)",
                            planned.position, shape.shape_id, shape.text[:40])

        if fill.speaker_notes:
            slide.notes_slide.notes_text_frame.text = fill.speaker_notes
        log.info("Pos %d filled: %d text, %d table, %d chart", planned.position,
                 len(fill.text_fills), len(fill.table_fills), len(fill.chart_fills))

    # 6. master / layout fields
    owners = {str(o.part.partname): o for m in prs.slide_masters for o in [m, *m.slide_layouts]}
    for mf in plan.master_fills:
        element = _shape_element(owners[mf.part]._element, mf.shape_id)
        fill_text_body(_text_body(element), [ParaFill(text=mf.text, style_ref=0)])
        log.info("Master field %s #%d -> %r", mf.part, mf.shape_id, mf.text)

    prs.core_properties.title = plan.deck_title
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    log.info("Draft PPTX saved: %s", out_path)
    return out_path
