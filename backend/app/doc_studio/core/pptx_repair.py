#!/usr/bin/env python3
# Purpose: Repair malformed PPTX packages while preserving every recoverable slide and part.
# Flow: Normalize OPC relationships and XML, remove irreparable slides, then atomically write a repaired deck.
"""
pptx_repair.py - validate every slide of a .pptx, repair what can be repaired,
and remove slides that cannot be repaired.

    from core.pptx_repair import repair_pptx
    report = repair_pptx("deck.pptx")            # writes deck_repaired.pptx
    print(report.summary())

Strategy per slide (in presentation order):
    1. VALIDATE  - part exists, XML well-formed, relationships + IDs consistent.
    2. REPAIR    - fix everything that has a safe fix (see CHECKS below).
    3. REMOVE    - if a problem has no safe fix, the slide is deleted together
                   with every part that only that slide used (notes, media...).

CHECKS (all are also *repairs* unless marked [fatal]):
  Package / presentation.xml
    - [Content_Types].xml missing/malformed -> rebuilt; missing Default/Override added
    - presentation.xml missing / unparsable                         [raises]
    - sldId: missing/invalid/duplicate/out-of-range id (256..2^31-1) -> reassigned
    - sldId: missing r:id, r:id not in rels, wrong rel type -> re-linked to an
      orphan slide relationship if one exists, otherwise entry dropped
    - sldId: two entries pointing to the same slide -> duplicate entry dropped
    - sldMasterId / sldLayoutId ids not unique or < 2^31 -> reassigned
    - notesMasterIdLst missing while a notesMaster rel exists -> added
    - custShowLst and p14 section entries pointing at removed slides -> cleaned
  Slide part
    - part missing                                                   [fatal]
    - XML malformed -> lxml recovery parse; still broken             [fatal]
    - root element is not <p:sld>, no <p:cSld>/<p:spTree>            [fatal]
  Slide relationships (_rels/slideN.xml.rels)
    - rels part missing / malformed -> recreated / recovered
    - Relationship with no Id / duplicate Id -> new Id
    - Relationship with no Target -> dropped; no Type -> inferred or dropped
    - Backslash / percent-encoded / wrong-case targets -> normalised
    - Internal target missing (incl. broken sub-parts, e.g. chart -> workbook):
        * not referenced by the slide XML -> relationship dropped
        * referenced -> referencing element (pic, graphicFrame, hyperlink,
          picture fill...) removed          (disable with drop_broken_elements=False,
          which turns it into [fatal])
    - Missing slideLayout relationship -> attached to a valid layout; layout
      without a slideMaster relationship -> attached to a valid master;
      none available                                                 [fatal]
    - notesSlide missing/invalid -> notes dropped; back-link to slide and link
      to notesMaster restored
  Slide XML
    - r:id / r:embed / r:link / r:pict / r:dm / r:lo / r:qs / r:cs ... that do
      not resolve (or empty r:embed / r:link) -> see "referenced" above
    - shape <p:cNvPr>: missing / non-numeric / duplicate id, missing name -> fixed
    - shape without nvXxPr / cNvPr / cNvXxPr / nvPr -> skeleton inserted
    - spTree without nvGrpSpPr / grpSpPr -> inserted
    - connector stCxn/endCxn pointing to unknown shape ids -> removed
    - <p:timing> spTgt/bldP spid pointing to unknown shape -> timing removed
    - internal slide-jump links to slides that were removed -> link removed
"""
from __future__ import annotations

import os
import posixpath
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional
from urllib.parse import quote, unquote

from lxml import etree

# --------------------------------------------------------------------------
# Namespaces / constants
# --------------------------------------------------------------------------
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"

CT_PREFIX = "application/vnd.openxmlformats-officedocument."
CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"

PART_CT = {  # relationship type suffix -> content type of the target part
    "slide": CT_PREFIX + "presentationml.slide+xml",
    "slideLayout": CT_PREFIX + "presentationml.slideLayout+xml",
    "slideMaster": CT_PREFIX + "presentationml.slideMaster+xml",
    "notesSlide": CT_PREFIX + "presentationml.notesSlide+xml",
    "notesMaster": CT_PREFIX + "presentationml.notesMaster+xml",
    "theme": CT_PREFIX + "theme+xml",
    "chart": CT_PREFIX + "drawingml.chart+xml",
}
DEFAULT_CT = {
    "rels": CT_RELS, "xml": "application/xml",
    "png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg",
    "gif": "image/gif", "bmp": "image/bmp", "tif": "image/tiff",
    "tiff": "image/tiff", "emf": "image/x-emf", "wmf": "image/x-wmf",
    "svg": "image/svg+xml", "mp4": "video/mp4", "mp3": "audio/mpeg",
    "wav": "audio/wav", "bin": CT_PREFIX + "oleObject",
    "xlsx": CT_PREFIX + "spreadsheetml.sheet",
    "vml": CT_PREFIX + "vmlDrawing",
}
FOLDER_TYPE = {  # folder name -> relationship type suffix (for missing Type)
    "slideLayouts": "slideLayout", "slideMasters": "slideMaster",
    "notesSlides": "notesSlide", "notesMasters": "notesMaster",
    "media": "image", "charts": "chart", "theme": "theme",
}
NV_MAP = {  # shape element -> (nv wrapper, cNvXxPr)
    "sp": ("nvSpPr", "cNvSpPr"), "pic": ("nvPicPr", "cNvPicPr"),
    "grpSp": ("nvGrpSpPr", "cNvGrpSpPr"), "spTree": ("nvGrpSpPr", "cNvGrpSpPr"),
    "cxnSp": ("nvCxnSpPr", "cNvCxnSpPr"),
    "graphicFrame": ("nvGraphicFramePr", "cNvGraphicFramePr"),
}
SHAPE_ANCESTORS = ("pic", "graphicFrame", "sp", "cxnSp", "contentPart")
MAX_SLD_ID = 2147483647


# Build an lxml qualified name from an XML namespace and local tag.
# Return the brace-delimited representation required by lxml element APIs.
def q(ns: str, tag: str) -> str:
    return f"{{{ns}}}{tag}"


# Extract an element's namespace-independent tag name.
# Return the local portion used throughout package structure checks.
def local(el) -> str:
    return etree.QName(el).localname


# Distinguish XML elements from comments and other non-element nodes.
# Return true only when lxml exposes the node tag as a string.
def is_el(el) -> bool:
    return isinstance(el.tag, str)


# Derive the OPC relationships-part name for a package part.
# Return the sibling _rels path with the required .rels suffix.
def rels_name(part: str) -> str:
    d, b = posixpath.split(part)
    return posixpath.join(d, "_rels", b + ".rels")


# Resolve an OPC relationship target relative to its source part.
# Normalize slash styles and decoding while preserving root-relative targets.
def resolve(source: str, target: str) -> str:
    target = unquote(target.replace("\\", "/").strip())
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(posixpath.dirname(source), target))


# Create an encoded OPC relationship target from one source part to another.
# Return a relative path suitable for a relationship Target attribute.
def relative(source: str, part: str) -> str:
    base = posixpath.dirname(source) or "."
    return quote(posixpath.relpath(part, base))


# --------------------------------------------------------------------------
# Public result types
# --------------------------------------------------------------------------
class PptxRepairError(Exception):
    """The package is too damaged to process at all."""


class _Fatal(Exception):
    """Slide cannot be repaired -> it will be removed."""


@dataclass
class Issue:
    slide: Optional[int]      # 1-based original position, None = package level
    code: str
    message: str
    repaired: bool = True


@dataclass
class Report:
    input_path: str
    output_path: str
    slides_total: int = 0
    slides_removed: List[int] = field(default_factory=list)
    issues: List[Issue] = field(default_factory=list)

    # Calculate how many original slides remain after repair processing.
    # Return the total count minus every recorded removed slide.
    @property
    def slides_kept(self) -> int:
        return self.slides_total - len(self.slides_removed)

    # Format the repair outcome and individual issues for human inspection.
    # Return a newline-separated summary of package paths, counts, and fixes.
    def summary(self) -> str:
        lines = [f"{self.input_path} -> {self.output_path}",
                 f"slides: {self.slides_total} total, {self.slides_kept} kept, "
                 f"{len(self.slides_removed)} removed {self.slides_removed or ''}"]
        for i in self.issues:
            where = f"slide {i.slide}" if i.slide else "package"
            lines.append(f"  [{'fixed' if i.repaired else 'REMOVED'}] {where}: "
                         f"{i.code} - {i.message}")
        return "\n".join(lines)


# --------------------------------------------------------------------------
# Package helpers
# --------------------------------------------------------------------------
class _Rels:
    # Load or create the relationships document associated with one source part.
    # Track whether its XML was created or changed so it can be saved later.
    def __init__(self, pkg: "_Pkg", source: str):
        self.source = source
        self.name = rels_name(source)
        self.created = False
        self.dirty = False
        root = pkg.parse(self.name)
        if root is None and pkg.locate(self.name):
            root = pkg.parse(self.name, recover=True)
            self.dirty = root is not None
        if root is None or local(root) != "Relationships":
            root = etree.Element(q(NS_PR, "Relationships"), nsmap={None: NS_PR})
            self.created = True
        self.root = root

    # Return only XML Relationship children from the managed relationships root.
    # Exclude comments and non-Relationship nodes from caller iteration.
    def items(self):
        return [e for e in self.root if is_el(e) and local(e) == "Relationship"]

    # Find one relationship using its relationship identifier.
    # Return the matching XML element or None when the identifier is absent.
    def get(self, rid):
        for e in self.items():
            if e.get("Id") == rid:
                return e
        return None

    # Filter relationships to the requested Office relationship-type suffix.
    # Return only elements whose Type matches the shared relationship base URI.
    def of_type(self, suffix):
        return [e for e in self.items() if e.get("Type") == RT + suffix]

    # Generate the next unused relationship identifier for this part.
    # Return an rId value that does not collide with existing relationships.
    def new_id(self):
        ids = {e.get("Id") for e in self.items()}
        i = 1
        while f"rId{i}" in ids:
            i += 1
        return f"rId{i}"

    # Append a typed relationship targeting another package part.
    # Mark the relationship set dirty and return its generated identifier.
    def add(self, typ_suffix, target):
        rid = self.new_id()
        etree.SubElement(self.root, q(NS_PR, "Relationship"),
                         Id=rid, Type=RT + typ_suffix, Target=target)
        self.dirty = True
        return rid

    # Remove one relationship element when it is attached to this root.
    # Mark the set dirty so the package writer persists the deletion.
    def remove(self, elem):
        if elem.getparent() is not None:
            self.root.remove(elem)
            self.dirty = True

    # Write pending relationship XML changes back into the package.
    # Clear the created and dirty markers after a successful package update.
    def save(self, pkg: "_Pkg"):
        if self.dirty or self.created:
            pkg.put_xml(self.name, self.root)
            self.created = False
            self.dirty = False


class _CT:
    # Load the content-types manifest or initialize a replacement when unusable.
    # Record whether callers must treat the manifest as rebuilt.
    def __init__(self, pkg: "_Pkg"):
        root = pkg.parse("[Content_Types].xml")
        if root is None:
            root = pkg.parse("[Content_Types].xml", recover=True)
        self.rebuilt = root is None or local(root) != "Types"
        if self.rebuilt:
            root = etree.Element(q(NS_CT, "Types"), nsmap={None: NS_CT})
        self.root = root

    # Find the declared content type for a package part.
    # Prefer exact overrides and fall back to extension-level defaults.
    def _lookup(self, part):
        for e in self.root:
            if is_el(e) and local(e) == "Override" and \
                    e.get("PartName", "").lstrip("/").lower() == part.lower():
                return e.get("ContentType")
        ext = posixpath.splitext(part)[1].lstrip(".").lower()
        for e in self.root:
            if is_el(e) and local(e) == "Default" and \
                    e.get("Extension", "").lower() == ext:
                return e.get("ContentType")
        return None

    # Ensure a package part has a recognized content-type declaration.
    # Return whether an override or default declaration was added.
    def ensure(self, part, rel_suffix=None) -> bool:
        """Make sure `part` has a content type. Returns True if it changed."""
        if self._lookup(part):
            return False
        ext = posixpath.splitext(part)[1].lstrip(".").lower()
        if rel_suffix in PART_CT and ext in ("xml", ""):
            etree.SubElement(self.root, q(NS_CT, "Override"),
                             PartName="/" + part, ContentType=PART_CT[rel_suffix])
            return True
        if ext in DEFAULT_CT:
            etree.SubElement(self.root, q(NS_CT, "Default"),
                             Extension=ext, ContentType=DEFAULT_CT[ext])
            return True
        return False

    # Remove an exact content-type override for a deleted package part.
    # Leave shared extension defaults untouched for other parts.
    def drop_override(self, part):
        for e in list(self.root):
            if is_el(e) and local(e) == "Override" and \
                    e.get("PartName", "").lstrip("/") == part:
                self.root.remove(e)

    # Persist the content-types manifest after ensuring core XML defaults.
    # Write the final manifest into the standard OPC package location.
    def save(self, pkg):
        for ext in ("rels", "xml"):  # always present in a valid package
            self.ensure("x." + ext)
        pkg.put_xml("[Content_Types].xml", self.root)


class _Pkg:
    # Load readable parts from a PPTX archive into an in-memory OPC package.
    # Raise a repair error when the input cannot be opened as a ZIP container.
    def __init__(self, path: str):
        self.parts: Dict[str, bytes] = {}
        self._rels: Dict[str, _Rels] = {}
        try:
            with zipfile.ZipFile(path) as z:
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    name = info.filename.replace("\\", "/").lstrip("/")
                    try:
                        self.parts[name] = z.read(info)
                    except Exception:  # corrupt member == missing part
                        pass
        except zipfile.BadZipFile as e:
            raise PptxRepairError(f"not a valid zip/OPC package: {e}") from e
        self._lower = None

    # -- lookup ------------------------------------------------------------
    # Locate a package part using exact matching with case-insensitive fallback.
    # Return its stored path or None when no equivalent part exists.
    def locate(self, name: str) -> Optional[str]:
        if name in self.parts:
            return name
        if self._lower is None or len(self._lower) != len(self.parts):
            self._lower = {k.lower(): k for k in self.parts}
        return self._lower.get(name.lower())

    # -- xml ---------------------------------------------------------------
    # Parse XML from a named package part with optional tolerant recovery.
    # Return None when the part is absent or cannot be parsed under the selected mode.
    def parse(self, name: str, recover: bool = False):
        real = self.locate(name)
        if real is None:
            return None
        try:
            parser = etree.XMLParser(recover=recover, resolve_entities=False,
                                     no_network=True, remove_blank_text=False)
            root = etree.fromstring(self.parts[real], parser)
            return root
        except (etree.XMLSyntaxError, ValueError):
            return None

    # Serialize an XML root and store it under its existing or requested part name.
    # Preserve the package's canonical part casing when the part already exists.
    def put_xml(self, name: str, root):
        real = self.locate(name) or name
        self.parts[real] = etree.tostring(root, xml_declaration=True,
                                          encoding="UTF-8", standalone=True)

    # Get the cached relationship manager for a source part.
    # Create and cache one on first access so edits share the same XML state.
    def rels(self, source: str) -> _Rels:
        if source not in self._rels:
            self._rels[source] = _Rels(self, source)
        return self._rels[source]

    # Flush each loaded relationship manager into its package relationships part.
    # Ensure all deferred relationship edits are serialized before package output.
    def flush_rels(self):
        for r in self._rels.values():
            r.save(self)

    # Delete a package part together with its direct relationships document.
    # Remove any cached relationship manager so it cannot be flushed later.
    def delete(self, name: str):
        self.parts.pop(name, None)
        self.parts.pop(rels_name(name), None)
        self._rels.pop(name, None)

    # Locate the presentation's main document part through root relationships.
    # Fall back to the conventional path or raise when no presentation exists.
    def main_part(self) -> str:
        root = self.parse("_rels/.rels", recover=True)
        if root is not None:
            for e in root:
                if is_el(e) and e.get("Type") == RT + "officeDocument":
                    loc = self.locate(resolve("", e.get("Target", "")))
                    if loc:
                        return loc
        loc = self.locate("ppt/presentation.xml")
        if not loc:
            raise PptxRepairError("presentation part not found")
        return loc

    # Traverse internal relationship targets reachable from the package root.
    # Return the set of existing parts still referenced by the package graph.
    def reachable(self) -> set:
        seen, stack = set(), [""]
        while stack:
            src = stack.pop()
            rroot = self.rels(src).root if src in self._rels else \
                self.parse(rels_name(src) if src else "_rels/.rels", recover=True)
            if rroot is None:
                continue
            for e in rroot:
                if not is_el(e) or e.get("TargetMode") == "External" \
                        or not e.get("Target"):
                    continue
                loc = self.locate(resolve(src, e.get("Target")))
                if loc and loc not in seen:
                    seen.add(loc)
                    stack.append(loc)
        return seen


# Verify that a dependent XML part and its internal relationships are intact.
# Return false on parse failures, missing targets, or recursively broken descendants.
def _part_ok(pkg: _Pkg, part: str, seen: set) -> bool:
    """Sub-part sanity: XML parses and every internal rel target exists."""
    if part in seen:
        return True
    seen.add(part)
    if part.endswith(".xml") and pkg.parse(part) is None:
        return False
    if pkg.locate(rels_name(part)):
        root = pkg.parse(rels_name(part), recover=True)
        if root is None:
            return False
        for e in root:
            if not is_el(e) or e.get("TargetMode") == "External":
                continue
            loc = pkg.locate(resolve(part, e.get("Target", "")))
            if not loc or not _part_ok(pkg, loc, seen):
                return False
    return True


# --------------------------------------------------------------------------
# Layout / master chain (shared by all slides)
# --------------------------------------------------------------------------
# Verify a slide layout can resolve to a valid slide master.
# Repair missing master links when a valid candidate is available and report success.
def _layout_ok(pkg: _Pkg, ct: _CT, layout: str, log) -> bool:
    if pkg.parse(layout) is None:
        return False
    lrels = pkg.rels(layout)
    good = [r for r in lrels.of_type("slideMaster") if r.get("Target") and
            pkg.locate(resolve(layout, r.get("Target")))]
    if not good:
        cands = sorted(n for n in pkg.parts
                       if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n)
                       and pkg.parse(n) is not None)
        if not cands:
            return False
        for r in lrels.of_type("slideMaster"):
            lrels.remove(r)
        lrels.add("slideMaster", relative(layout, cands[0]))
        log("layout-master", f"{layout} re-attached to {cands[0]}")
    return True


# --------------------------------------------------------------------------
# Slide validation + repair
# --------------------------------------------------------------------------
# Remove or neutralize the smallest XML structure using a dangling relationship.
# Raise a fatal error instead when the configured policy prohibits element removal.
def _drop_reference(el, drop_broken: bool):
    """Remove the smallest element that makes sense for a dangling r:* attr."""
    if not drop_broken:
        raise _Fatal("dangling relationship reference")
    name = local(el)
    parent = el.getparent()
    if parent is None:
        return
    if name.startswith("hlink") or name in ("snd", "audioFile", "videoFile",
                                             "wavAudioFile", "quickTimeFile"):
        parent.remove(el)
        return
    if name == "blip":
        bf = parent  # a:blipFill / p:blipFill
        holder = bf.getparent()
        if holder is not None and local(holder) == "pic":
            holder.getparent().remove(holder)
        elif holder is not None and local(holder) == "bgPr":
            new = etree.Element(q(NS_A, "noFill"))
            holder.replace(bf, new)
        elif holder is not None:
            holder.remove(bf)
        return
    node = el
    while node is not None:
        if is_el(node) and local(node) in SHAPE_ANCESTORS:
            node.getparent().remove(node)
            return
        node = node.getparent()
    parent.remove(el)


# Validate one slide part and repair its relationships, layout, shapes, and timing.
# Persist repaired slide and relationship XML or raise _Fatal when recovery is impossible.
def _check_slide(pkg: _Pkg, ct: _CT, slide: str, drop_broken: bool, log):
    # ---- slide part -------------------------------------------------------
    if pkg.locate(slide) is None:
        raise _Fatal("slide part is missing from the package")
    slide = pkg.locate(slide)
    root = pkg.parse(slide)
    if root is None:
        root = pkg.parse(slide, recover=True)
        if root is None or root.tag != q(NS_P, "sld"):
            raise _Fatal("slide XML is malformed and cannot be recovered")
        log("xml-malformed", "slide XML recovered by tolerant parser")
    if root.tag != q(NS_P, "sld"):
        raise _Fatal(f"root element is <{local(root)}>, expected <p:sld>")
    sp_tree = root.find(f"{q(NS_P, 'cSld')}/{q(NS_P, 'spTree')}")
    if sp_tree is None:
        raise _Fatal("slide has no <p:cSld>/<p:spTree>")
    if ct.ensure(slide, "slide"):
        log("content-type", "content type for slide part added")

    # ---- relationships ----------------------------------------------------
    rels = pkg.rels(slide)
    if rels.created:
        log("rels-missing", "slide relationships part was missing/unusable; recreated")
    seen_ids = set()
    targets: Dict[str, str] = {}     # rId -> resolved internal part
    dangling: Dict[str, object] = {}  # rId -> relationship element
    for r in rels.items():
        tgt, typ, rid = r.get("Target"), r.get("Type"), r.get("Id")
        if not tgt:
            rels.remove(r)
            log("rel-no-target", f"relationship {rid!r} without Target dropped")
            continue
        external = r.get("TargetMode") == "External"
        if not typ:
            folder = posixpath.basename(posixpath.dirname(resolve(slide, tgt)))
            suffix = FOLDER_TYPE.get(folder)
            if suffix is None or external:
                rels.remove(r)
                log("rel-no-type", f"relationship {rid!r} without Type dropped")
                continue
            r.set("Type", RT + suffix)
            rels.dirty = True
            log("rel-no-type", f"Type of {rid!r} inferred as {suffix}")
        if not rid or rid in seen_ids:
            new = rels.new_id()
            r.set("Id", new)
            rels.dirty = True
            log("rel-id", f"missing/duplicate Id {rid!r} replaced by {new}")
            rid = new
        seen_ids.add(rid)
        if external:
            continue
        want = resolve(slide, tgt)
        loc = pkg.locate(want)
        if loc is None:
            dangling[rid] = r
            continue
        if "\\" in tgt or loc != want or tgt != relative(slide, loc):
            r.set("Target", relative(slide, loc))
            rels.dirty = True
            log("rel-target", f"target of {rid!r} normalised to {loc}")
        targets[rid] = loc
        suffix = (r.get("Type") or "").replace(RT, "")
        if suffix not in ("slideLayout", "notesSlide", "slide", "slideMaster",
                          "notesMaster") and not _part_ok(pkg, loc, set()):
            dangling[rid] = r
            del targets[rid]
            continue
        if ct.ensure(loc, suffix):
            log("content-type", f"content type for {loc} added")

    # ---- layout (required, exactly one) ----------------------------------
    layouts = rels.of_type("slideLayout")
    good = [r for r in layouts if r.get("Id") in targets and
            _layout_ok(pkg, ct, targets[r.get("Id")], log)]
    if not good:
        cands = sorted(n for n in pkg.parts
                       if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n))
        pick = next((c for c in cands if _layout_ok(pkg, ct, c, log)), None)
        if pick is None:
            raise _Fatal("no valid slideLayout available for this slide")
        for r in layouts:
            dangling.pop(r.get("Id"), None)
            rels.remove(r)
        rels.add("slideLayout", relative(slide, pick))
        log("slide-layout", f"layout relationship (re)attached to {pick}")
    else:
        for extra in good[1:]:
            rels.remove(extra)
            log("slide-layout", "extra slideLayout relationship dropped")

    # ---- dangling r:* references in XML ----------------------------------
    for el in list(root.iter()):
        if not is_el(el) or el.getparent() is None and el is not root:
            continue
        for key, val in list(el.attrib.items()):
            if not key.startswith("{" + NS_R + "}"):
                continue
            attr = etree.QName(key).localname
            empty_bad = attr in ("embed", "link") and val == ""
            if val == "" and not empty_bad:
                continue
            rel = rels.get(val)
            bad = empty_bad or rel is None or val in dangling
            if bad:
                if el.getparent() is None and el is not root:
                    continue
                _drop_reference(el, drop_broken)
                log("dangling-ref",
                    f"<{local(el)} r:{attr}={val!r}> pointed to a missing "
                    "relationship/part; element removed")
                break

    # relationships that are dangling are useless now -> drop
    for rid, r in dangling.items():
        rels.remove(r)

    # ---- notes slide ------------------------------------------------------
    notes_rels = rels.of_type("notesSlide")
    for i, r in enumerate(notes_rels):
        tgt = targets.get(r.get("Id"))
        ok = tgt is not None and i == 0 and pkg.parse(tgt) is not None
        if ok:
            nrels = pkg.rels(tgt)
            if not any(pkg.locate(resolve(tgt, x.get("Target", ""))) == slide
                       for x in nrels.of_type("slide")):
                nrels.add("slide", relative(tgt, slide))
                log("notes-backlink", "notesSlide -> slide relationship restored")
            masters = [x for x in nrels.of_type("notesMaster")
                       if pkg.locate(resolve(tgt, x.get("Target", "")))]
            if not masters:
                cands = sorted(n for n in pkg.parts if re.fullmatch(
                    r"ppt/notesMasters/notesMaster\d+\.xml", n))
                if cands:
                    for x in nrels.of_type("notesMaster"):
                        nrels.remove(x)
                    nrels.add("notesMaster", relative(tgt, cands[0]))
                    log("notes-master", "notesSlide re-attached to notesMaster")
                else:
                    ok = False
        if not ok:
            rels.remove(r)
            log("notes", "unusable notes slide dropped")

    # ---- shape structure + ids -------------------------------------------
    for el in list(root.iter()):
        if not is_el(el) or etree.QName(el).namespace != NS_P:
            continue
        nm = local(el)
        if nm not in NV_MAP:
            continue
        nv_name, c_name = NV_MAP[nm]
        nv = el.find(q(NS_P, nv_name))
        if nv is None:
            nv = etree.Element(q(NS_P, nv_name))
            el.insert(0, nv)
            log("shape-nv", f"<p:{nm}> had no <p:{nv_name}>; inserted")
        if nv.find(q(NS_P, "cNvPr")) is None:
            nv.insert(0, etree.Element(q(NS_P, "cNvPr"), id="0", name=""))
        if nv.find(q(NS_P, c_name)) is None:
            nv.insert(1, etree.Element(q(NS_P, c_name)))
        if nv.find(q(NS_P, "nvPr")) is None:
            nv.append(etree.Element(q(NS_P, "nvPr")))
        if nm == "spTree" and el.find(q(NS_P, "grpSpPr")) is None:
            nv.addnext(etree.Element(q(NS_P, "grpSpPr")))
            log("shape-nv", "<p:spTree> had no <p:grpSpPr>; inserted")

    cnv = [e for e in root.iter(q(NS_P, "cNvPr"))]
    used, valid_max = set(), 0
    for e in cnv:
        v = e.get("id", "")
        if v.isdigit() and 1 <= int(v) <= 4294967295:
            valid_max = max(valid_max, int(v))
    for e in cnv:
        v = e.get("id", "")
        good_id = v.isdigit() and 1 <= int(v) <= 4294967295 and int(v) not in used
        if not good_id:
            valid_max += 1
            e.set("id", str(valid_max))
            log("shape-id", f"invalid/missing/duplicate shape id {v!r} -> {valid_max}")
        used.add(int(e.get("id")))
        if e.get("name") is None:
            e.set("name", f"Shape {e.get('id')}")
    for tag in ("stCxn", "endCxn"):
        for e in list(root.iter(q(NS_A, tag))):
            v = e.get("id", "")
            if not v.isdigit() or int(v) not in used:
                e.getparent().remove(e)
                log("connector", f"{tag} referencing unknown shape {v!r} removed")

    # ---- animations reference shape ids ----------------------------------
    timing = root.find(q(NS_P, "timing"))
    if timing is not None:
        for e in timing.iter(q(NS_P, "spTgt"), q(NS_P, "bldP"), q(NS_P, "bldGraphic")):
            v = e.get("spid", "")
            if not v.isdigit() or int(v) not in used:
                root.remove(timing)
                log("timing", f"animation targets unknown shape {v!r}; <p:timing> removed")
                break

    # ---- commit ------------------------------------------------------------
    pkg.put_xml(slide, root)
    rels.save(pkg)


# --------------------------------------------------------------------------
# Presentation-level helpers
# --------------------------------------------------------------------------
# Normalize slide-master and slide-layout identifiers across their shared ID space.
# Update affected package parts and report every reassigned identifier through the logger.
def _fix_master_layout_ids(pkg: _Pkg, pres, pres_part: str, pres_rels: _Rels, log):
    """sldMasterId / sldLayoutId share one id space (>= 2^31) and must be unique."""
    holders = []  # (element, is_master)
    lst = pres.find(q(NS_P, "sldMasterIdLst"))
    masters = []
    if lst is not None:
        for e in lst:
            if is_el(e):
                holders.append(e)
                rel = pres_rels.get(e.get(q(NS_R, "id")))
                if rel is not None and rel.get("Target"):
                    loc = pkg.locate(resolve(pres_part, rel.get("Target")))
                    if loc:
                        masters.append(loc)
    layout_roots = {}
    for m in masters:
        mroot = pkg.parse(m)
        if mroot is None:
            continue
        for e in mroot.iter(q(NS_P, "sldLayoutId")):
            holders.append(e)
        layout_roots[m] = mroot
    used, ids = set(), [int(e.get("id")) for e in holders
                        if e.get("id", "").isdigit()]
    nxt = max([2147483647] + ids)
    changed = set()
    for e in holders:
        v = e.get("id", "")
        if not (v.isdigit() and 2147483648 <= int(v) <= 4294967295
                and int(v) not in used):
            nxt += 1
            e.set("id", str(nxt))
            log("master-id", f"master/layout id {v!r} -> {nxt}")
            for m, r in layout_roots.items():
                if e in list(r.iter(q(NS_P, "sldLayoutId"))):
                    changed.add(m)
        used.add(int(e.get("id")))
    for m in changed:
        pkg.put_xml(m, layout_roots[m])


# Remove a slide entry and, where safe, its presentation relationship and references.
# Clean related custom-show and section identifiers that point to the removed slide.
def _remove_entry(pres, pres_rels, sld, rid, sld_num_id, drop_rel: bool):
    parent = sld.getparent()
    if parent is not None:
        parent.remove(sld)
    if drop_rel and rid:
        for e in pres.iter(q(NS_P, "sldId")):
            if e.get(q(NS_R, "id")) == rid:  # still referenced elsewhere
                drop_rel = False
                break
        if drop_rel:
            r = pres_rels.get(rid)
            if r is not None:
                pres_rels.remove(r)
    for e in list(pres.iter(q(NS_P, "sldId"))):  # custom shows
        if e.getparent() is not None and local(e.getparent()) == "sldLst" \
                and e.get(q(NS_R, "id")) == rid and drop_rel:
            e.getparent().remove(e)
    for e in list(pres.iter(q(NS_P14, "sldId"))):  # PowerPoint sections
        if sld_num_id and e.get("id") == sld_num_id:
            e.getparent().remove(e)


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
# Repair a PPTX package without modifying its input archive.
# Return a detailed report after writing an atomically produced repaired presentation.
def repair_pptx(path: str, output_path: Optional[str] = None,
                drop_broken_elements: bool = True) -> Report:
    """
    Validate every slide in `path`; repair broken relationships / ids; remove
    slides that cannot be repaired. The result is written to `output_path`
    (default: '<name>_repaired.pptx') - the input file is never modified.

    drop_broken_elements: when a slide XML element references a missing part
        (e.g. a picture whose image is gone) True removes just that element;
        False treats the slide as unrepairable and removes the whole slide.
    Returns a Report. Raises PptxRepairError if the package itself is unusable.
    """
    if output_path is None:
        stem, ext = os.path.splitext(path)
        output_path = f"{stem}_repaired{ext or '.pptx'}"
    report = Report(path, output_path)

    # Record a package-level repair issue in the result report.
    # Keep issue creation consistent with the nested per-slide loggers below.
    def plog(code, msg, repaired=True):
        report.issues.append(Issue(None, code, msg, repaired))

    pkg = _Pkg(path)
    ct = _CT(pkg)
    if ct.rebuilt:
        plog("content-types", "[Content_Types].xml missing/malformed; rebuilt")
    pres_part = pkg.main_part()
    pres = pkg.parse(pres_part)
    if pres is None:
        pres = pkg.parse(pres_part, recover=True)
        if pres is None or local(pres) != "presentation":
            raise PptxRepairError("presentation.xml is not recoverable")
        plog("presentation-xml", "presentation.xml recovered by tolerant parser")
    pres_rels = pkg.rels(pres_part)
    before = pkg.reachable()

    _fix_master_layout_ids(pkg, pres, pres_part, pres_rels, plog)

    # notesMasterIdLst must exist when the package has a notes master
    nm_rels = [r for r in pres_rels.of_type("notesMaster")
               if pkg.locate(resolve(pres_part, r.get("Target", "")))]
    if nm_rels and pres.find(q(NS_P, "notesMasterIdLst")) is None:
        lst = etree.Element(q(NS_P, "notesMasterIdLst"))
        etree.SubElement(lst, q(NS_P, "notesMasterId"),
                         {q(NS_R, "id"): nm_rels[0].get("Id")})
        anchor = pres.find(q(NS_P, "sldMasterIdLst"))
        if anchor is not None:
            anchor.addnext(lst)
        else:
            pres.insert(0, lst)
        plog("notes-master-list", "notesMasterIdLst added to presentation.xml")

    sld_lst = pres.find(q(NS_P, "sldIdLst"))
    entries = [e for e in (sld_lst if sld_lst is not None else []) if is_el(e)
               and local(e) == "sldId"]
    report.slides_total = len(entries)

    referenced = {e.get(q(NS_R, "id")) for e in entries}
    orphans = [r for r in pres_rels.of_type("slide")
               if r.get("Id") not in referenced and r.get("TargetMode") != "External"
               and r.get("Target")
               and pkg.locate(resolve(pres_part, r.get("Target")))]
    valid_ids = [int(e.get("id")) for e in entries if e.get("id", "").isdigit()
                 and 256 <= int(e.get("id")) <= MAX_SLD_ID]
    next_id = max(valid_ids + [255])
    used_ids, seen_rids, kept_parts = set(), set(), {}

    # Validate and retain or remove one presentation slide entry.
    # Update slide identifiers and report state while preserving recoverable parts.
    def process(idx, sld, first_pass=True):
        nonlocal next_id
        num = idx + 1
        rid = sld.get(q(NS_R, "id"))

        # Record an issue associated with this original slide position.
        # Capture the current slide number without duplicating report append logic.
        def log(code, msg, repaired=True):
            report.issues.append(Issue(num, code, msg, repaired))

        # -- resolve the slide part through presentation.xml.rels ----------
        rel = pres_rels.get(rid) if rid else None
        if rel is None or rel.get("Type") != RT + "slide" or rid in seen_rids:
            dup = rid in seen_rids
            if orphans:
                rel = orphans.pop(0)
                rid = rel.get("Id")
                sld.set(q(NS_R, "id"), rid)
                log("sldId-rid", f"sldId re-linked to orphan slide relationship {rid}")
            else:
                _remove_entry(pres, pres_rels, sld, rid, sld.get("id"), not dup)
                report.slides_removed.append(num)
                log("sldId-rid", "sldId has no usable slide relationship"
                    if not dup else "duplicate sldId entry dropped", False)
                return None
        seen_rids.add(rid)

        v = sld.get("id", "")
        if not (v.isdigit() and 256 <= int(v) <= MAX_SLD_ID) or int(v) in used_ids:
            next_id += 1
            sld.set("id", str(next_id))
            log("sldId-id", f"invalid/duplicate slide id {v!r} -> {next_id}")
        used_ids.add(int(sld.get("id")))

        target = resolve(pres_part, rel.get("Target", ""))
        try:
            _check_slide(pkg, ct, target, drop_broken_elements, log)
            kept_parts[num] = (sld, target)
        except _Fatal as why:
            _remove_entry(pres, pres_rels, sld, rid, sld.get("id"), True)
            report.slides_removed.append(num)
            log("slide-removed", str(why), False)
        return None

    for i, sld in enumerate(entries):
        process(i, sld)

    # slide-jump hyperlinks to slides removed above -> re-run validation
    if report.slides_removed:
        pkg.flush_rels()
        for num, (sld, target) in list(kept_parts.items()):
            # Record revalidation issues against the retained slide's original number.
            # Bind the loop number as a default so each callback keeps its own slide context.
            def log2(code, msg, repaired=True, _n=num):
                report.issues.append(Issue(_n, code, msg, repaired))
            try:
                _check_slide(pkg, ct, target, drop_broken_elements, log2)
            except _Fatal as why:
                rid = sld.get(q(NS_R, "id"))
                _remove_entry(pres, pres_rels, sld, rid, sld.get("id"), True)
                report.slides_removed.append(num)
                log2("slide-removed", str(why), False)

    pkg.put_xml(pres_part, pres)
    pkg.flush_rels()

    # garbage-collect parts that only removed slides used
    after = pkg.reachable()
    for part in sorted(before - after):
        ct.drop_override(part)
        pkg.delete(part)

    ct.save(pkg)
    if ct.ensure("_rels/.rels"):
        pass

    # ---- write atomically ---------------------------------------------------
    out_dir = os.path.dirname(os.path.abspath(output_path))
    fd, tmp = tempfile.mkstemp(suffix=".pptx", dir=out_dir)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", pkg.parts["[Content_Types].xml"])
            for name, data in pkg.parts.items():
                if name != "[Content_Types].xml":
                    z.writestr(name, data)
        os.replace(tmp, output_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    report.slides_removed.sort()
    return report


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        sys.exit("usage: python pptx_repair.py input.pptx [output.pptx]")
    print(repair_pptx(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None).summary())
