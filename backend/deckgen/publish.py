"""Final artifact verification and atomic publication for impersonated decks."""

import hashlib
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import pymupdf
from pptx import Presentation

from deckgen.render import pptx_to_pdf
from deckgen.validate import validate_pptx


class PublishDestinationError(PermissionError):
    """The verified deck could not replace its destination, usually because it is open."""


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _smoke_test(path: Path, render_dir: Path) -> None:
    """Open the staged package with python-pptx and render every slide with LibreOffice."""
    presentation = Presentation(str(path))
    if not presentation.slides:
        raise RuntimeError(f"Generated PowerPoint has no slides: {path}")

    pdf_path = pptx_to_pdf(path, render_dir)
    with pymupdf.open(pdf_path) as pdf:
        if pdf.page_count != len(presentation.slides):
            raise RuntimeError(
                f"LibreOffice rendered {pdf.page_count} page(s) from "
                f"{len(presentation.slides)} slide(s) in {path}"
            )


def publish_pptx(source: Path, destination: Path, original: Path | None = None) -> str:
    """Verify a staged copy, then atomically publish it and return its SHA-256 digest."""
    if not source.is_file():
        raise FileNotFoundError(f"Generated PowerPoint does not exist: {source}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, staged_name = tempfile.mkstemp(
        prefix=f".{destination.stem}_", suffix=destination.suffix or ".pptx",
        dir=destination.parent,
    )
    os.close(descriptor)
    staged = Path(staged_name)
    try:
        shutil.copyfile(source, staged)
        if not zipfile.is_zipfile(staged):
            raise RuntimeError(f"Staged PowerPoint is not a valid ZIP package: {staged}")

        source_hash = sha256_file(source)
        staged_hash = sha256_file(staged)
        if staged_hash != source_hash:
            raise RuntimeError(
                f"Staged PowerPoint hash mismatch: source={source_hash}, staged={staged_hash}"
            )

        validate_pptx(staged, original=original)
        with tempfile.TemporaryDirectory(prefix="pptx_publish_render_") as render_dir:
            _smoke_test(staged, Path(render_dir))

        try:
            os.replace(staged, destination)
        except PermissionError as exc:
            raise PublishDestinationError(
                f"Could not atomically replace PowerPoint destination {destination}: {exc}"
            ) from exc
        published_hash = sha256_file(destination)
        if published_hash != source_hash:
            raise RuntimeError(
                f"Published PowerPoint hash mismatch: source={source_hash}, "
                f"published={published_hash}"
            )
        return published_hash
    finally:
        if staged.exists():
            staged.unlink()
