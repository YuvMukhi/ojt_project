"""Mandatory OOXML validation gate for generated decks.

Wraps the vendored PPTXSchemaValidator (scripts/office/, adapted from deloitte-pptx-creator) so
every deck this skill produces is checked for well-formed XML, valid relationships/content-types,
unique ids, and PowerPoint-fatal patterns the XSD alone wouldn't catch, before it is ever handed
back as a finished file. validate_pptx() is called from pipeline.py right after build_deck() and
raises with the validator's findings on failure, instead of silently shipping a possibly-corrupt
deck.
"""

import contextlib
import io
import sys
import tempfile
import zipfile
from pathlib import Path

_OFFICE_DIR = Path(__file__).resolve().parent.parent / "scripts" / "office"
if str(_OFFICE_DIR) not in sys.path:
    # validators/pptx.py and validators/base.py use absolute imports ("from helpers import ..."),
    # written assuming scripts/office/ is run as a script from its own directory. Since this
    # vendored tree is used as a library here, its own directory must be added to sys.path first.
    sys.path.insert(0, str(_OFFICE_DIR))

from helpers import safe_extract  # noqa: E402 (path setup above must precede this import)
from validators import PPTXSchemaValidator  # noqa: E402

def _validate_modern_comment_references(path: Path) -> None:
    """Reject invalid PowerPoint modern-comments references."""

    from lxml import etree

    COMMENT_REL_TAG = (
        "{http://schemas.microsoft.com/office/powerpoint/2018/8/main}"
        "commentRel"
    )

    REL_ID = (
        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
        "id"
    )

    PACKAGE_REL_TAG = (
        "{http://schemas.openxmlformats.org/package/2006/relationships}"
        "Relationship"
    )

    MODERN_COMMENTS_REL_TYPE = (
        "http://schemas.microsoft.com/office/2018/10/relationships/comments"
    )

    errors = []

    with zipfile.ZipFile(path, "r") as package:
        names = set(package.namelist())

        for slide_name in sorted(names):
            if not (
                slide_name.startswith("ppt/slides/slide")
                and slide_name.endswith(".xml")
                and "/" not in slide_name[len("ppt/slides/"):]
            ):
                continue

            slide_root = etree.fromstring(package.read(slide_name))
            comment_refs = list(slide_root.iter(COMMENT_REL_TAG))

            if not comment_refs:
                continue

            filename = slide_name.rsplit("/", 1)[-1]
            rels_name = f"ppt/slides/_rels/{filename}.rels"

            relationships = {}

            if rels_name in names:
                rels_root = etree.fromstring(package.read(rels_name))

                for rel in rels_root.iter(PACKAGE_REL_TAG):
                    rid = rel.get("Id")

                    if rid:
                        relationships[rid] = rel

            for element in comment_refs:
                rid = element.get(REL_ID)

                if not rid:
                    errors.append(
                        f"{slide_name}: modern commentRel is missing r:id"
                    )
                    continue

                relationship = relationships.get(rid)

                if relationship is None:
                    errors.append(
                        f"{slide_name}: modern commentRel references "
                        f"missing relationship {rid}"
                    )
                    continue

                if relationship.get("Type") != MODERN_COMMENTS_REL_TYPE:
                    errors.append(
                        f"{slide_name}: relationship {rid} has an "
                        f"unexpected type: {relationship.get('Type')}"
                    )

                if relationship.get("TargetMode", "Internal") != "Internal":
                    errors.append(
                        f"{slide_name}: modern comments relationship "
                        f"{rid} must be internal"
                    )

    if errors:
        raise RuntimeError(
            "PowerPoint modern-comments integrity validation failed:\n"
            + "\n".join(errors)
        )


def validate_pptx(path: Path, original: Path | None = None, verbose: bool = False) -> bool:
    """Validate a .pptx file's OOXML structure. Returns True on success; raises RuntimeError
    (with the validator's findings) on failure."""

    _validate_modern_comment_references(path)

    with tempfile.TemporaryDirectory(prefix="pptx_validate_") as tmp:
        unpacked_dir = Path(tmp)
        try:
            with zipfile.ZipFile(path, "r") as zf:
                safe_extract(zf, unpacked_dir)
        except (zipfile.BadZipFile, ValueError, OSError) as exc:
            raise RuntimeError(f"Cannot unpack {path} for validation: {exc}") from exc

        validator = PPTXSchemaValidator(unpacked_dir, original, verbose=verbose)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            success = validator.validate()

        if not success:
            raise RuntimeError(
                f"Generated deck failed OOXML validation: {path}\n{buffer.getvalue()}"
            )
        return True
