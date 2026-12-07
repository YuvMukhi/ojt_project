# Purpose: Build and check a source-to-slide plan before a generated deck can be published.
# Flow: parse Markdown sections -> validate the agent's slide map (including that it varies
# diagram_type across slides rather than reusing one layout) -> inspect PPTX text and
# inherited template paragraphs -> validate the reviewer's rendered-slide QA report.

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_ALLOWED_TEMPLATE_PREFIXES = (
    "deloitte refers to one or more",
    "deloitte asia pacific limited is a company",
    "this communication contains general information only",
    "no representations warranties or undertakings",
    "2026 deloitte",
)

# Fixed vocabulary for slide_plan.json's 'diagram_type' — a closed set (rather than free
# text) is what makes the repetition check below enforceable instead of a style suggestion.
VALID_DIAGRAM_TYPES = {
    "card_row",
    "tier_stack",
    "timeline_horizontal",
    "two_column_compare",
    "matrix_grid",
    "stat_callout",
    "half_bleed_image",
    "icon_text_rows",
    "title_only",
}
MAX_DIAGRAM_TYPE_SHARE = 0.6
MAX_CONSECUTIVE_SAME_DIAGRAM_TYPE = 3


# Compute the SHA-256 digest for one input file.
# Return the hexadecimal hash used to identify immutable pipeline inputs.
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# Parse Markdown level-two headings into ordered, nonempty content sections.
# Return heading and body records or reject duplicate or empty sections.
def parse_content_sections(markdown: str) -> list[dict[str, str]]:
    matches = list(_HEADING_RE.finditer(markdown))
    if not matches:
        raise ValueError("content.md must contain at least one level-two section heading.")
    sections: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, match in enumerate(matches):
        heading = match.group(1).strip()
        if heading in seen:
            raise ValueError(f"content.md contains a duplicate section heading: {heading}")
        seen.add(heading)
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        body = markdown[match.end():end].strip()
        if not body:
            raise ValueError(f"content.md section has no body content: {heading}")
        sections.append({"heading": heading, "body": body})
    return sections


# Validate each planned slide against source sections and required presentation fields.
# Normalize source references in place and return the approved plan.
def validate_slide_plan(plan: dict, markdown: str) -> dict:
    sections = parse_content_sections(markdown)
    headings = [section["heading"] for section in sections]
    if not isinstance(plan, dict) or not isinstance(plan.get("slides"), list) or not plan["slides"]:
        raise ValueError("slide_plan.json must contain a non-empty 'slides' array.")

    heading_index = {heading: index for index, heading in enumerate(headings)}
    for number, slide in enumerate(plan["slides"], start=1):
        if not isinstance(slide, dict):
            raise ValueError(f"Slide plan entry {number} must be an object.")
        for key in ("title", "takeaway", "layout"):
            if not isinstance(slide.get(key), str) or not slide[key].strip():
                raise ValueError(f"Slide plan entry {number} needs a non-empty '{key}'.")
        refs = slide.get("source_sections")
        if not isinstance(refs, list) or any(not isinstance(ref, str) for ref in refs):
            raise ValueError(f"Slide plan entry {number} needs a 'source_sections' string array.")
        refs = [ref[3:].strip() if ref.startswith("## ") else ref for ref in refs]
        slide["source_sections"] = refs
        unknown = [ref for ref in refs if ref not in heading_index]
        if unknown:
            raise ValueError(f"Slide plan entry {number} references unknown content sections: {unknown}")
        points = slide.get("key_points", [])
        if not isinstance(points, list) or any(not isinstance(point, str) or not point.strip() for point in points):
            raise ValueError(f"Slide plan entry {number} has invalid 'key_points'.")
        if refs and not points:
            raise ValueError(f"Content slide {number} must preserve at least one source key point.")
        visual = slide.get("visual")
        if not isinstance(visual, (str, dict)) or not visual:
            raise ValueError(f"Slide plan entry {number} needs a topic-relevant visual description.")
        if "use_icons" in slide and not isinstance(slide["use_icons"], bool):
            raise ValueError(f"Slide plan entry {number} has a non-boolean 'use_icons' value.")
        diagram_type = slide.get("diagram_type")
        if diagram_type not in VALID_DIAGRAM_TYPES:
            raise ValueError(
                f"Slide plan entry {number} needs a 'diagram_type' from {sorted(VALID_DIAGRAM_TYPES)}."
            )

    validate_layout_variety(plan)
    return plan


# Enforce variety limits for the slide plan's selected diagram types.
# Return summary counts or reject dominant and consecutive layout repetition.
def validate_layout_variety(plan: dict) -> dict:
    """Fail closed when the plan reuses one diagram_type for most of the deck.

    Mirrors the deloitte-pptx-creator skill's own "Don't repeat the same layout" rule, but as a
    deterministic gate rather than a suggestion the generating agent can quietly skip.
    """
    diagram_types = [
        slide["diagram_type"] for slide in plan["slides"] if slide.get("diagram_type") != "title_only"
    ]
    if len(diagram_types) < 4:
        return {"status": "passed", "content_slides_checked": len(diagram_types)}

    counts = Counter(diagram_types)
    dominant_type, dominant_count = counts.most_common(1)[0]
    share = dominant_count / len(diagram_types)
    if share > MAX_DIAGRAM_TYPE_SHARE:
        raise ValueError(
            f"Slide plan reuses diagram_type '{dominant_type}' on {dominant_count}/{len(diagram_types)} "
            f"content slides ({share:.0%}, max {MAX_DIAGRAM_TYPE_SHARE:.0%}) — vary the visual "
            "treatment across slides instead of repeating one layout."
        )

    longest_run = current_run = 1
    current_type = diagram_types[0]
    for diagram_type in diagram_types[1:]:
        current_run = current_run + 1 if diagram_type == current_type else 1
        current_type = diagram_type
        longest_run = max(longest_run, current_run)
    if longest_run > MAX_CONSECUTIVE_SAME_DIAGRAM_TYPE:
        raise ValueError(
            f"Slide plan repeats the same diagram_type on {longest_run} consecutive content slides "
            f"(max allowed: {MAX_CONSECUTIVE_SAME_DIAGRAM_TYPE}) — vary the layout between adjacent slides."
        )

    return {
        "status": "passed",
        "content_slides_checked": len(diagram_types),
        "diagram_type_counts": dict(counts),
    }


# Load a JSON slide plan from disk and validate it against the Markdown source.
# Raise a domain-specific error when JSON parsing or plan validation fails.
def read_slide_plan(path: Path, markdown: str) -> dict:
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read a valid slide plan from {path}: {error}") from error
    return validate_slide_plan(plan, markdown)


# Check whether any slide explicitly requests the optional icon-processing stage.
# Return true as soon as a slide's use_icons flag is enabled.
def slide_plan_requests_icons(plan: dict) -> bool:
    return any(slide.get("use_icons", False) for slide in plan.get("slides", []))


# Resolve the presentation's ordered slide relationships to package part paths.
# Return an empty list for a missing slide list or reject broken slide relationships.
def slide_parts(package: zipfile.ZipFile) -> list[str]:
    presentation = ET.fromstring(package.read("ppt/presentation.xml"))
    rels_root = ET.fromstring(package.read("ppt/_rels/presentation.xml.rels"))
    rels = {rel.get("Id"): rel.get("Target") for rel in rels_root.findall(f"{{{REL_NS}}}Relationship")}
    slide_list = presentation.find(f"{{{P_NS}}}sldIdLst")
    if slide_list is None:
        return []
    parts: list[str] = []
    for slide_id in slide_list.findall(f"{{{P_NS}}}sldId"):
        relation_id = slide_id.get(f"{{{R_NS}}}id")
        target = rels.get(relation_id or "")
        if not target:
            raise ValueError(f"Presentation references a missing slide relationship: {relation_id}")
        part = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("ppt", target))
        parts.append(part)
    return parts


# Extract nonempty paragraph text from a single slide XML part.
# Return paragraphs with individual text runs joined into readable strings.
def _paragraphs_from_slide(package: zipfile.ZipFile, part: str) -> list[str]:
    root = ET.fromstring(package.read(part))
    paragraphs: list[str] = []
    for paragraph in root.findall(f".//{{{A_NS}}}p"):
        text = " ".join((node.text or "") for node in paragraph.findall(f".//{{{A_NS}}}t")).strip()
        if text:
            paragraphs.append(text)
    return paragraphs


# Extract each slide's text as one newline-separated string.
# Return slide text in presentation order for deck-level validation.
def extract_slide_texts(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as package:
        return ["\n".join(_paragraphs_from_slide(package, part)) for part in slide_parts(package)]


# Flatten all nonempty slide paragraphs from a PPTX package.
# Return the ordered paragraph list for template-content comparison.
def extract_slide_paragraphs(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as package:
        return [
            paragraph
            for part in slide_parts(package)
            for paragraph in _paragraphs_from_slide(package, part)
        ]


# Canonicalize text for case-insensitive, punctuation-insensitive comparisons.
# Return normalized Unicode text with whitespace collapsed to single spaces.
def _normalise(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join("".join(char if char.isalnum() else " " for char in value).split())


# Validate generated deck text against its slide plan and original template.
# Return a passed summary or reject missing slides and stale template content.
def validate_deck_content(deck_path: Path, template_path: Path, plan: dict, markdown: str) -> dict:
    slide_texts = extract_slide_texts(deck_path)
    if not slide_texts:
        raise ValueError("Generated deck has no slides.")
    if len(slide_texts) != len(plan["slides"]):
        raise ValueError(
            f"Generated deck has {len(slide_texts)} slides but the plan has {len(plan['slides'])}."
        )

    source_text = _normalise(markdown)
    all_output = _normalise("\n".join(slide_texts))
    stale: list[str] = []
    for paragraph in extract_slide_paragraphs(template_path):
        candidate = _normalise(paragraph)
        if len(candidate) < 24 or candidate in source_text:
            continue
        if any(candidate.startswith(prefix) for prefix in _ALLOWED_TEMPLATE_PREFIXES):
            continue
        if candidate in all_output:
            stale.append(paragraph)
    if stale:
        raise ValueError("Generated deck retained unrelated template content: " + " | ".join(stale[:5]))

    return {
        "status": "passed",
        "slides_checked": len(slide_texts),
        "planned_slides_checked": len(plan["slides"]),
        "stale_template_paragraphs": 0,
    }


# Validate the reviewer-generated visual QA report for every final slide.
# Return a passed summary only when all slides are rendered and issue-free.
def validate_visual_qa_report(path: Path, slide_count: int) -> dict:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read visual QA report {path}: {error}") from error
    if not isinstance(report, dict) or str(report.get("status", "")).casefold() not in {"passed", "pass"}:
        raise ValueError("Visual QA report must have status 'passed'.")
    entries = report.get("slides")
    if not isinstance(entries, list) or len(entries) != slide_count:
        raise ValueError(f"Visual QA must contain one entry for each of the {slide_count} final slides.")
    numbers = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Visual QA slide entries must be objects.")
        number = entry.get("slide_number")
        numbers.append(number)
        if entry.get("rendered") is not True or str(entry.get("status", "")).casefold() not in {"passed", "pass"}:
            raise ValueError(f"Slide {number} was not rendered and visually approved.")
        issues = entry.get("issues")
        if not isinstance(issues, list):
            raise ValueError(f"Slide {number} visual QA must provide an issues array.")
        if issues:
            raise ValueError(f"Slide {number} has unresolved visual issues: {issues}")
    if numbers != list(range(1, slide_count + 1)):
        raise ValueError("Visual QA slide entries must cover every final slide in order.")
    return {"status": "passed", "slides_reviewed": slide_count}
