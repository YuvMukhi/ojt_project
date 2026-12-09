"""OOXML level helpers: unpacking the PPTX to XML and resolving inherited text formatting.

PowerPoint text formatting is inherited along this chain (first value found wins):
    run rPr -> paragraph pPr -> shape lstStyle -> layout placeholder -> master placeholder
    -> master txStyles (title/body/other)   or   presentation defaultTextStyle (for text boxes)
"""

import zipfile
from pathlib import Path

from lxml import etree
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

from deckgen.log import get_logger

log = get_logger(__name__)

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
}
DIAGRAM_URI = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
EMU_PER_PT = 12700
DEFAULT_LR_INSET = 91440
DEFAULT_TB_INSET = 45720


def delete_slide(prs, slide) -> None:
    """Remove a slide (its sldIdLst entry + presentation.xml.rels relationship).

    Shared with profiler.py, which adds a throwaway slide via prs.slides.add_slide(layout) to
    profile an otherwise-unused layout, then removes it to restore the inspected Presentation.
    """
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        if sld_id.id == slide.slide_id:
            rid = sld_id.rId
            sld_id_lst.remove(sld_id)
            prs.part.drop_rel(rid)
            return


def unpack_to_xml(pptx_path: Path, out_dir: Path) -> Path:
    """Step 2.1.1: convert the PPTX package to a folder of XML parts for inspection."""
    out_dir.mkdir(parents=True, exist_ok=True)
    xml_parts = 0
    with zipfile.ZipFile(pptx_path) as package:
        for name in package.namelist():
            target = out_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = package.read(name)
            if name.endswith((".xml", ".rels")):
                data = etree.tostring(etree.fromstring(data), pretty_print=True, xml_declaration=True,
                                      encoding="UTF-8", standalone=True)
                xml_parts += 1
            target.write_bytes(data)
    log.info("Unpacked %s -> %s (%d XML parts)", pptx_path.name, out_dir, xml_parts)
    return out_dir


def theme_fonts(prs) -> dict[str, str]:
    master = prs.slide_masters[0]
    theme_part = master.part.part_related_by(RT.THEME)
    theme = etree.fromstring(theme_part.blob)
    major = theme.find(".//a:fontScheme/a:majorFont/a:latin", NS).get("typeface")
    minor = theme.find(".//a:fontScheme/a:minorFont/a:latin", NS).get("typeface")
    log.info("Theme fonts: major='%s' minor='%s'", major, minor)
    return {"major": major, "minor": minor}


def resolve_typeface(typeface: str | None, fonts: dict[str, str], is_title: bool) -> str:
    if not typeface:
        return fonts["major"] if is_title else fonts["minor"]
    if typeface.startswith("+mj"):
        return fonts["major"]
    if typeface.startswith("+mn"):
        return fonts["minor"]
    return typeface


def _title_like(ph_type: str | None) -> bool:
    return ph_type in {"TITLE", "CENTER_TITLE"}


class StyleChain:
    """Ordered list of style containers for one shape."""

    def __init__(self, shape, prs, ph_type: str | None):
        self.containers: list = []
        self.body_prs: list = []
        self.is_title = _title_like(ph_type)
        own_lst = shape._element.find(".//p:txBody/a:lstStyle", NS)
        if own_lst is not None:
            self.containers.append(own_lst)
        own_body = shape._element.find(".//p:txBody/a:bodyPr", NS)
        if own_body is not None:
            self.body_prs.append(own_body)

        if shape.is_placeholder:
            layout_ph = shape._base_placeholder if hasattr(shape, "_base_placeholder") else None
            master_ph = layout_ph._base_placeholder if layout_ph is not None and hasattr(layout_ph, "_base_placeholder") else None
            for base in (layout_ph, master_ph):
                if base is None:
                    continue
                lst = base._element.find(".//p:txBody/a:lstStyle", NS)
                if lst is not None:
                    self.containers.append(lst)
                body = base._element.find(".//p:txBody/a:bodyPr", NS)
                if body is not None:
                    self.body_prs.append(body)
            tx_styles = shape.part.slide_layout.slide_master._element.find("p:txStyles", NS)
            style_tag = "p:titleStyle" if self.is_title else ("p:otherStyle" if ph_type in {"FOOTER", "DATE", "SLIDE_NUMBER"} else "p:bodyStyle")
            style = tx_styles.find(style_tag, NS) if tx_styles is not None else None
            if style is not None:
                self.containers.append(style)
        else:
            default_style = prs._element.find("p:defaultTextStyle", NS)
            if default_style is not None:
                self.containers.append(default_style)

    def _lvl(self, level: int) -> list:
        tag = f"a:lvl{level + 1}pPr"
        return [lvl for c in self.containers if (lvl := c.find(tag, NS)) is not None]

    def def_rpr_attr(self, level: int, attr: str) -> str | None:
        for lvl in self._lvl(level):
            rpr = lvl.find("a:defRPr", NS)
            if rpr is not None and rpr.get(attr) is not None:
                return rpr.get(attr)
        return None

    def def_latin(self, level: int) -> str | None:
        for lvl in self._lvl(level):
            latin = lvl.find("a:defRPr/a:latin", NS)
            if latin is not None:
                return latin.get("typeface")
        return None

    def ppr_attr(self, level: int, attr: str) -> str | None:
        for lvl in self._lvl(level):
            if lvl.get(attr) is not None:
                return lvl.get(attr)
        return None

    def ppr_child(self, level: int, path: str):
        for lvl in self._lvl(level):
            child = lvl.find(path, NS)
            if child is not None:
                return child
        return None

    def body_attr(self, attr: str) -> str | None:
        for body in self.body_prs:
            if body.get(attr) is not None:
                return body.get(attr)
        return None

    def autofit(self) -> tuple[str, float]:
        """Returns ('normal'|'shape'|'none', font_scale)."""
        for body in self.body_prs:
            norm = body.find("a:normAutofit", NS)
            if norm is not None:
                return "normal", int(norm.get("fontScale", "100000")) / 100000
            if body.find("a:spAutoFit", NS) is not None:
                return "shape", 1.0
            if body.find("a:noAutofit", NS) is not None:
                return "none", 1.0
        return "none", 1.0
