"""All JSON contracts of the pipeline.

Two families:
* Profile models (built by code, enriched by the template analyst) -> template_profile.json
* Agent output models (strict structured outputs from the Responses API)
"""

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

# Template profile (code + analyst)

class BBox(BaseModel):
    x: int
    y: int
    w: int
    h: int


class ParagraphProto(BaseModel):
    """One existing paragraph of a text shape; used as a formatting prototype (style_ref)."""
    index: int
    level: int
    text: str
    bold: bool
    italic: bool
    font_size_pt: float
    font_name: str
    has_bullet: bool
    alignment: str
    space_before_pt: float = 0.0      # the paragraph's own / inherited spcBef (pt)
    space_after_pt: float = 0.0       # the paragraph's own / inherited spcAft (pt)


class Capacity(BaseModel):
    usable_width_pt: float
    usable_height_pt: float
    font_size_pt: float
    line_height_pt: float
    vertical_insets_pt: float
    chars_per_line: int
    max_lines: int
    max_chars: int
    original_chars: int
    single_line: bool
    grows_with_text: bool


class TableInfo(BaseModel):
    rows: int
    cols: int
    cells: list[list[str]]


class ChartInfo(BaseModel):
    chart_type: str
    categories: list[str]
    series_names: list[str]


class ShapeProfile(BaseModel):
    shape_id: int
    name: str
    kind: Literal["text", "placeholder", "picture", "table", "chart", "smartart", "graphic", "other"]
    placeholder_type: Optional[str] = None
    placeholder_idx: Optional[int] = None
    bbox: BBox
    rotation: float = 0.0
    group_path: list[int] = Field(default_factory=list)
    text: str = ""
    paragraphs: list[ParagraphProto] = Field(default_factory=list)
    wrap: bool = True
    autofit: str = "none"
    capacity: Optional[Capacity] = None
    table: Optional[TableInfo] = None
    chart: Optional[ChartInfo] = None
    # ---- filled by the template analyst ----
    cls: Optional[str] = None            # content | ordinal | fixed | master_field | decorative
    role: Optional[str] = None
    item_index: Optional[int] = None
    confidence: Optional[float] = None
    needs_review: bool = False
    # True for a body text area the pipeline adds to a title-only design (deckgen/bodyregion.py). It does not
    # exist in the template; engine.py creates it on the cloned slide before filling it.
    generated: bool = False


class SlideAnalysisInfo(BaseModel):
    purpose: str = ""
    category: str = ""
    best_for: list[str] = Field(default_factory=list)
    background: str = "light"
    has_title: bool = False
    item_count: int = 0
    items_removable: bool = False
    reading_order: str = ""
    icon_meanings: list[str] = Field(default_factory=list)
    exclude: bool = False
    exclude_reason: str = ""
    analyst_disagreements: int = 0


class SlideProfile(BaseModel):
    index: int                           # 1-based position in the template; negative for a
                                          # synthetic layout-fallback entry (see is_synthetic_layout)
    slide_id: int
    layout_name: str
    layout_part: str = ""                # OPC partname of this slide's slideLayout, e.g.
                                          # "/ppt/slideLayouts/slideLayout12.xml" (layout display
                                          # names aren't guaranteed unique, partnames are)
    hidden: bool
    render_png: str = ""
    marked_png: str = ""
    shapes: list[ShapeProfile]
    analysis: SlideAnalysisInfo = Field(default_factory=SlideAnalysisInfo)
    # True for a slide synthesized directly from an otherwise-unused slideLayout (the bounded
    # "create a new layout" fallback), rather than profiled from a real slide in the template.
    is_synthetic_layout: bool = False
    # Fraction (0.0-1.0) of the slide area covered by picture-kind shapes; code-derived (no LLM),
    # computed before the template analyst runs -- see catalog.py::is_section_separator.
    image_coverage_pct: float = 0.0
    # Set at run time by constant_library.merge_constant_designs() for a design taken from the constant template
    # (a second .pptx): the file it is cloned from, its slide number there, and its layout there. layout_name /
    # layout_part then name the USER template layout the cloned slide is placed on. "" / None = user template.
    source_file: str = ""
    source_index: Optional[int] = None
    source_layout_part: str = ""
    # Also set by merge_constant_designs(): the constant design's text already carries the USER template's font
    # faces and sizes in `shapes` (engine.retype_constant_slide writes them into the slide XML); tables take
    # retype_body_font and their explicit sizes are scaled by retype_table_scale. master_fields_from = the user
    # template slide whose footer / date / slide-number placeholders replace the constant deck's own.
    retype_body_font: str = ""
    retype_table_scale: float = 1.0
    master_fields_from: Optional[int] = None


class MasterTextShape(BaseModel):
    part: str                            # e.g. /ppt/slideLayouts/slideLayout3.xml
    shape_id: int
    text: str


class TemplateProfile(BaseModel):
    source_file: str
    sha256: str
    slide_width_emu: int
    slide_height_emu: int
    theme_fonts: dict[str, str]
    master_text_shapes: list[MasterTextShape]
    slides: list[SlideProfile]
    # Set by cover.resolve_cover() on every run.
    cover_slide_index: Optional[int] = None   # template design used as the title page (position 1)
    cover_inferred: bool = False              # True = template had no cover; a stand-in was chosen
    # Set by cover.resolve_cover() when the template HAS a real cover (geometry scan of the whole slide,
    # so the title is found wherever it sits - centre, bottom, side - not only top-left):
    cover_detected_by: str = ""               # "slide-scan" | "analyst" | "stand-in" | ""
    cover_title_shape_id: Optional[int] = None
    cover_subtitle_shape_id: Optional[int] = None
    cover_date_shape_ids: list[int] = Field(default_factory=list)   # "Month Year" style fields
    cover_note_shape_ids: list[int] = Field(default_factory=list)   # template-user instruction notes
    # Set by sections.resolve_section_designs() on every run: template designs used as section dividers.
    section_slide_indices: list[int] = Field(default_factory=list)
    section_title_shape_ids: dict[int, int] = Field(default_factory=dict)        # design -> title shape
    section_number_shape_ids: dict[int, list[int]] = Field(default_factory=dict)  # design -> "01" shapes
    # Set by cover.resolve_closing() on every run: the template's LAST slide, always appended unchanged as the
    # deck's final slide and never used for generated content. None when the template has a single slide.
    closing_slide_index: Optional[int] = None


# Extracted source content (Document Intelligence)

class SourceSection(BaseModel):
    section_id: str
    heading: str
    level: int
    markdown: str


class ExtractedDocument(BaseModel):
    source_file: str
    page_count: int
    sections: list[SourceSection]
    tables_markdown: list[str]


# Agent outputs (strict)

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- Template analyst ----
class ShapeAnalysis(_Strict):
    shape_id: int
    cls: Literal["content", "ordinal", "fixed", "master_field", "decorative"]
    role: Literal["title", "subtitle", "heading", "body", "bullets", "label", "caption",
                  "number", "kpi_value", "quote", "table", "chart", "picture", "other"]
    item_index: Optional[int] = Field(description="0-based index of the repeating item in reading order, null if not part of an item")
    confidence: float = Field(description="0.0-1.0")


class SlideAnalysis(_Strict):
    purpose: str
    category: str
    best_for: list[str]
    background: Literal["dark", "light", "mixed"]
    has_title: bool
    item_count: int
    items_removable: bool
    reading_order: str
    icon_meanings: list[str]
    exclude: bool
    exclude_reason: str
    shapes: list[ShapeAnalysis]


# ---- Content agent ----
class KeyMessage(_Strict):
    id: str
    message: str
    source_refs: list[str]


class ContentItem(_Strict):
    heading: str
    body: str
    bullets: list[str]
    source_refs: list[str]


class ContentTable(_Strict):
    headers: list[str]
    rows: list[list[str]]


class ChartSeries(_Strict):
    name: str
    values: list[float]


class ContentChart(_Strict):
    chart_type: Literal["bar", "column", "line", "pie", "other"]
    categories: list[str]
    series: list[ChartSeries]


class ContentSlide(_Strict):
    order: int
    intent: Literal["cover", "agenda", "section", "content", "summary", "closing"]
    content_shape: Literal["title_only", "text", "list", "process", "timeline", "comparison", "pillars",
                           "cards", "radial", "kpi", "table", "chart", "quote", "other"]
    title: Optional[str] = Field(default= None, description= "slide title;  null if the slide has none")
    subtitle: Optional[str] = Field(default= None, description= "slide subtitle; null if slide has none")
    items: list[ContentItem]
    table: Optional[ContentTable]
    chart: Optional[ContentChart]
    key_message_ids: list[str]
    candidate_template_slides: list[int]
    speaker_notes: str
    source_refs: list[str]


class ContentDeck(_Strict):
    deck_title: str
    deck_subtitle: str
    date_author_line: str
    audience: str
    key_messages: list[KeyMessage]
    slides: list[ContentSlide]


# ---- Planner (sequence) ----
class SequenceEntry(_Strict):
    position: int
    template_slide_index: int
    content_slide_order: Optional[int]
    rationale: str


class MasterFill(_Strict):
    part: str
    shape_id: int
    text: str


class DeckSequence(_Strict):
    slides: list[SequenceEntry]
    master_fills: list[MasterFill]
    uncovered_key_message_ids: list[str]


# ---- Planner (slot mapper) ----
class ParaFill(_Strict):
    text: str
    style_ref: int = Field(description="index of the shape's existing paragraph whose formatting to copy")


class TextFill(_Strict):
    shape_id: int
    paragraphs: list[ParaFill]


class TableFill(_Strict):
    shape_id: int
    rows: list[list[str]]


class ChartFill(_Strict):
    shape_id: int
    categories: list[str]
    series: list[ChartSeries]


class SlideFill(_Strict):
    text_fills: list[TextFill]
    table_fills: list[TableFill]
    chart_fills: list[ChartFill]
    remove_shape_ids: list[int]
    speaker_notes: str
    mapping_notes: str


# ---- QA ----
class QAIssue(_Strict):
    shape_id: Optional[int]
    issue_type: Literal["overflow", "overlap", "awkward_line_break", "empty_slot", "leftover_text",
                        "content_mismatch", "low_contrast", "repetition", "other"]
    severity: Literal["low", "medium", "high"]
    detail: str


class SlideReview(_Strict):
    slide_number: int
    score: float = Field(description="0-10")
    passed: bool
    issues: list[QAIssue]
    feedback: str = Field(description="concrete instruction for the writer, e.g. 'shorten to 4 bullets'")


class DeckReview(_Strict):
    overall_score: float = Field(description="0-100")
    flow_feedback: str
    consistency_issues: list[str]
    summary: str


# Plan + QA report (internal, written to disk)

class PlannedSlide(BaseModel):
    position: int
    template_slide_index: int
    content_slide_order: Optional[int]
    rationale: str
    fill: SlideFill
    kind: str = ""          # "section" for a subsection cover (divider) - lets the engine lay out its title


class SlidePlan(BaseModel):
    deck_title: str
    master_fills: list[MasterFill]
    slides: list[PlannedSlide]


class DeterministicIssue(BaseModel):
    slide_number: int
    shape_id: Optional[int]
    issue_type: str
    detail: str


class QAReport(BaseModel):
    overall_score: float
    slides: list[SlideReview]
    deck: DeckReview
    deterministic_issues: list[DeterministicIssue]


# Strict JSON schema helper for Responses API structured outputs


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic schema -> OpenAI strict schema (all keys required, no extras, no defaults)."""
    schema = model.model_json_schema()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("default", None)
            node.pop("title", None)
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for key, value in node.items():
                if key in ("properties", "$defs", "definitions") and isinstance(value, dict):
                    for value in node.values():
                        walk(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    return schema