"""Track 1: PPTX -> structural inspection -> renders -> template analyst -> template_profile.json """

from pathlib import Path

#Agents
from deckgen.agents.base import AzureAgents
from deckgen.agents.template_analyst import analyze_template

from deckgen.config import settings
from deckgen.log import get_logger

from deckgen.profiler import inspect_template
from deckgen.render import draw_marks, render_slides
from deckgen.schemas import TemplateProfile

log = get_logger(__name__)

RENDER_DIRNAME = "template_render"       # scratch renders of the template inside the run's work dir


def profile_template(agents: AzureAgents, template_path: Path, scratch_dir: Path) -> TemplateProfile:
    """Structural inspection + renders + template analyst for one .pptx. Renders and overlays go under
    `scratch_dir`; the caller owns (and deletes) that folder."""
    # 1. Structural inspection (python-pptx + lxml + Pillow capacity)
    profile = inspect_template(template_path)

    # 2. Render every slide (LibreOffice) + set-of-marks overlays (Pillow)
    # Synthetic layout-fallback entries have no corresponding rendered page (render_slides() only
    # ever produces one PNG per real page of the template), so they're excluded from this zip.
    pngs = render_slides(template_path, scratch_dir / "render", settings.render_width_px)
    real_slides = [s for s in profile.slides if not s.is_synthetic_layout]
    if len(pngs) != len(real_slides):
        log.warning("Rendered %d pages but %s has %d real slides", len(pngs), template_path.name, len(real_slides))
    marked_dir = scratch_dir / "marked"
    marked_dir.mkdir(parents=True, exist_ok=True)
    for slide, png in zip(real_slides, pngs):
        slide.render_png = str(png)
        slide.marked_png = str(draw_marks(png, slide.shapes, profile.slide_width_emu, profile.slide_height_emu,
                                          marked_dir / png.name))
    log.info("Set-of-marks overlays written to %s", marked_dir)

    # 3. Template analyst agent (vision), slide by slide, ANALYST_PASSES passes per slide with consensus
    profile = analyze_template(agents, profile)

    review = [(s.index, sh.shape_id) for s in profile.slides for sh in s.shapes if sh.needs_review]
    excluded = [s.index for s in profile.slides if s.analysis.exclude]
    log.info("Profile done: %d slides usable, %d excluded %s, %d shapes flagged for review",
             len(profile.slides) - len(excluded), len(excluded), excluded, len(review))
    return profile


def build_template_profile(agents: AzureAgents, template_path: Path, work_dir: Path) -> TemplateProfile:
    log.info("Profiling template %s", template_path.name)
    profile = profile_template(agents, template_path, work_dir / RENDER_DIRNAME)
    out_json = work_dir / "template_profile.json"
    out_json.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
    log.info("Template profile saved: %s", out_json)
    return profile
