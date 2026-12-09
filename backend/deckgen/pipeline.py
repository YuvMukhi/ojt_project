"""End-to-end orchestration.

  1. inputs: content file + PPTX template
  2. two tracks in parallel:
        [PPTX track]    structural profile -> renders -> template analyst -> template_profile.json
                        + the constant template's designs (constant_template.json) merged in as extra designs, retyped to the template's own fonts and sizes
        [content track] Document Intelligence -> sections
        then the content agent (needs profile + extracted content) -> content.json
  3. PPTX generator agent (deck planner + slot mapper) -> slide_plan.json
  4. deterministic engine -> PPTX; any slide the built deck shows blank is repaired and the deck rebuilt (never removed)
  5. mandatory OOXML validation gate (deckgen.validate) -- raises on a structurally invalid deck,
     then deckgen.deck_checks -- report only (logged + deck_checks.json, never blocks the output): Disabled
     first/last slide, blank slides, index/section/repeat/typography/placeholder findings
  6. quality check (only when QA_ENABLED=true): one pass, scores + feedback printed, nothing re-generated - Disabled
  7. verify the staged final PPTX, then atomically publish it
"""

import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

#Config
from deckgen.config import settings

#Log
from deckgen.log import get_logger, setup_logging

#Agents
from deckgen.agents.base import AzureAgents
from deckgen.agents.content_agent import generate_content
from deckgen.agents.planner import build_plan, repair_blank_slides

from deckgen.extract import extract_content
from deckgen.profile_builder import RENDER_DIRNAME, build_template_profile
from deckgen.catalog import protect_image_placeholders
from deckgen.cover import resolve_closing, resolve_cover
from deckgen.sections import report_empty_slides, ensure_sections, resolve_section_designs, split_dense_slides
from deckgen.bodyregion import add_body_regions
from deckgen.engine import build_deck
# from deckgen.publish import PublishDestinationError, publish_pptx

#Static slides
from deckgen.constant_library import merge_constant_designs

#Verification
from deckgen.validate import validate_pptx
from deckgen.qa import print_report, review_deck
from deckgen.deck_checks import check_deck, find_blank_slides


log = get_logger(__name__)


def run_pipeline(content_path: Path, template_path: Path, output_path: Path) -> Path:
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    work_dir = settings.work_dir / run_id
    work_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(str(work_dir / "pipeline.log"))
    started = time.perf_counter()
    log.info("Run %s | content=%s | template=%s | QA=%s", run_id, content_path, template_path, settings.qa_enabled)

    agents = AzureAgents()
    try:
        # ---- Step 2: PPTX track and content track run in parallel ----
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="track") as pool:
            profile_future = pool.submit(build_template_profile, agents, template_path, work_dir)
            
            content_future = pool.submit(extract_content, content_path, work_dir)
            document = content_future.result()
            log.info("Content track (extraction) finished")

            profile = profile_future.result()
            protect_image_placeholders(profile)    # "Photo" / "Replace with image" shapes are never refilled
            resolve_cover(profile, template_path)  # template slide 1 is always the title slide
            resolve_closing(profile)               # template's last slide is always the final slide, unchanged
            resolve_section_designs(profile)       # template designs used for the compulsory section dividers
            merge_constant_designs(profile, template_path)  # + constant template slides as extra content designs
            add_body_regions(profile, template_path)  # title-only designs get a body area (no title-only slides)
            log.info("PPTX track (template profile) finished")

        content = generate_content(agents, profile, document, work_dir)
        content = report_empty_slides(content)         # logs title-only content slides (kept, never removed)
        content = ensure_sections(content, document)   # compulsory divider in front of every section
        content = split_dense_slides(content)          # over-long slides -> continuation slides, never cut
        (work_dir / "content.json").write_text(content.model_dump_json(indent=2), encoding="utf-8")

        # ---- Step 3: PPTX generator agent -> Slide Plan JSON ----
        plan = build_plan(agents, profile, content, work_dir)

        # ---- Step 4: deterministic engine -> PPTX ----
        deck = build_deck(template_path, profile, plan, work_dir / "deck.pptx")
        # ---- Step 4b: blank-slide repair on the built deck (ground truth): one repair + rebuild. A slide that
        # is still blank is KEPT (never removed) and logged + reported in deck_checks.json ----
        blanks = find_blank_slides(deck, profile, plan, content)
        if blanks:
            log.warning("Built deck shows blank slide at %s -> repairing and rebuilding", blanks)
            plan = repair_blank_slides(plan, blanks, profile, content)
            (work_dir / "slide_plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
            deck = build_deck(template_path, profile, plan, work_dir / "deck.pptx")
            still = find_blank_slides(deck, profile, plan, content)
            if still:
                log.error("Blank Slide at position %s after repair", still)

        # ---- Step 5: mandatory OOXML validation gate ----
        validate_pptx(deck, original=template_path)
        log.info("Deck passed OOXML validation")
        # check_deck(deck, template_path, profile, plan, content, work_dir)   # report only (first/last/blank/...)

        # ---- Step 6: quality check (report only) ----
        # if settings.qa_enabled:
        #     report = review_deck(agents, deck, profile, plan, work_dir)
        #     print_report(report)
        # else:
        #     log.info("QA disabled")

        # ---- Step 7: verify the exact staged artifact, then publish atomically ----
        # output_path.parent.mkdir(parents=True, exist_ok=True)
        # try:
        #     published_hash = publish_pptx(deck, output_path, original=template_path)
        # except PublishDestinationError as exc:
        #     alt_path = output_path.with_name(f"{output_path.stem}_{int(time.time())}{output_path.suffix}")
        #     published_hash = publish_pptx(deck, alt_path, original=template_path)
        #     log.warning(
        #         "Could not publish directly to %s (%s) - file may be open in PowerPoint. "
        #         "Saved verified deck to %s (sha256=%s).",
        #         output_path, exc, alt_path, published_hash,
        #     )
        #     output_path = alt_path
        # log.info("Published verified PPTX: %s (sha256=%s)", output_path, published_hash)
        # ---- Step 7: return the validated PPTX ----
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if deck.resolve() != output_path.resolve():
            shutil.copy2(deck, output_path)
        log.info("Final validated PPTX: %s", output_path)
    finally:
        agents.close()
        shutil.rmtree(work_dir / RENDER_DIRNAME, ignore_errors=True)   # no cache: template renders are not kept

    log.info("Final PPTX: %s (%.1f min, artifacts in %s)", output_path, (time.perf_counter() - started) / 60, work_dir)
    return output_path