"""LibreOffice headless rendering (PPTX -> PDF -> PNG) and set-of-marks overlays.

LibreOffice is resolved cross-platform via deckgen.soffice.run_soffice() (PATH lookup + Windows
Program Files fallback + Linux sandbox AF_UNIX shim) instead of a hardcoded install path, so this
works unchanged on both Windows and Linux.
"""

from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from deckgen.log import get_logger

from deckgen.soffice import run_soffice

log = get_logger(__name__)

# Export hidden slides too, so page N of the PDF is always slide N of the deck.
_PDF_FILTER = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'


def pptx_to_pdf(pptx_path: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    args = [
        "--headless", "--norestore", "--convert-to", _PDF_FILTER,
        "--outdir", str(out_dir.resolve()), str(pptx_path.resolve()),
    ]
    log.info("Rendering %s to PDF with LibreOffice", pptx_path.name)
    # run_soffice() prepends an isolated -env:UserInstallation profile dir under the system temp
    # dir (short, flat path) so several renders can run in parallel and so LibreOffice's own
    # deeply nested profile files don't silently fail past Windows' 260-char MAX_PATH.
    result = run_soffice(args, capture_output=True, text=True, timeout=900)

    pdf_path = out_dir / f"{pptx_path.stem}.pdf"
    if result.returncode != 0 or not pdf_path.exists():
        raise RuntimeError(
            f"LibreOffice failed to create PDF: {pdf_path}\n"
            f"Exit code: {result.returncode}\n"
            f"stdout: {result.stdout}\n"
            f"stderr: {result.stderr}"
        )

    log.info("PDF ready: %s", pdf_path)
    return pdf_path


def pdf_to_pngs(pdf_path: Path, out_dir: Path, width_px: int) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(pdf_path)
    paths: list[Path] = []
    for number, page in enumerate(doc, start=1):
        zoom = width_px / page.rect.width
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        path = out_dir / f"slide_{number:03d}.png"
        pix.save(path)
        paths.append(path)
    log.info("Rendered %d slide images into %s", len(paths), out_dir)
    return paths


def render_slides(pptx_path: Path, out_dir: Path, width_px: int) -> list[Path]:
    pdf = pptx_to_pdf(pptx_path, out_dir)
    return pdf_to_pngs(pdf, out_dir / "png", width_px)


_MARK_COLORS = {
    "text": (230, 0, 126), "placeholder": (0, 112, 192), "picture": (0, 150, 80),
    "table": (200, 110, 0), "chart": (120, 60, 200), "smartart": (90, 90, 90), "other": (90, 90, 90),
}


def draw_marks(png_path: Path, shapes: list, slide_w: int, slide_h: int, out_path: Path) -> Path:
    """Draw each shape's bounding box and #ID on the rendered slide (set-of-marks prompting)."""
    image = Image.open(png_path).convert("RGB")
    draw = ImageDraw.Draw(image)
    sx, sy = image.width / slide_w, image.height / slide_h
    label_font = ImageFont.load_default(size=max(14, image.width // 90))
    for shape in shapes:
        color = _MARK_COLORS.get(shape.kind, (90, 90, 90))
        box = (shape.bbox.x * sx, shape.bbox.y * sy, (shape.bbox.x + shape.bbox.w) * sx, (shape.bbox.y + shape.bbox.h) * sy)
        draw.rectangle(box, outline=color, width=3)
        tag = f"#{shape.shape_id}"
        tw, th = draw.textbbox((0, 0), tag, font=label_font)[2:]
        draw.rectangle((box[0], box[1], box[0] + tw + 8, box[1] + th + 6), fill=color)
        draw.text((box[0] + 4, box[1] + 2), tag, fill=(255, 255, 255), font=label_font)
    image.save(out_path)
    return out_path
