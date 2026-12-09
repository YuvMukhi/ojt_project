"""Text measurement with Pillow's ImageFont using the template's real fonts.

Uses Windows font files on Windows and fontconfig on Linux/macOS.

On Windows a font is looked up in the system Fonts folder, the per-user Fonts folder and Office's cloud-font
cache (where PowerPoint keeps downloaded fonts such as Aptos or Neue Haas Grotesk Text Pro), by the family name
stored inside each font file - not only by a fixed list of file names.

When a template font is not installed at all, text is measured with Arial metrics (Times New Roman for serif,
Courier New for monospace families) made FONT_SUBSTITUTE_WIDTH (default 1.05) wider. Measuring with a narrower
substitute (Calibri used to be the fallback) under-counts lines: the text then needs more room than planned and
runs into the text below it. Metric-compatible substitutes (Carlito = Calibri, Liberation Sans = Arial, ...)
are exact and get no extra width.
"""

import math
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from deckgen.log import get_logger

log = get_logger(__name__)

# Fonts are rasterised at SCALE x point size so getlength() has sub-point precision.
SCALE = 4
_SAMPLE = "The quick brown fox jumps over the lazy dog. Strategy, operations & growth 2026"


# Common Windows font filenames.
# Keys: (family name, bold, italic)
_WINDOWS_FONT_FILES = {
    ("calibri", False, False): "calibri.ttf",
    ("calibri", True, False): "calibrib.ttf",
    ("calibri", False, True): "calibrii.ttf",
    ("calibri", True, True): "calibriz.ttf",

    ("arial", False, False): "arial.ttf",
    ("arial", True, False): "arialbd.ttf",
    ("arial", False, True): "ariali.ttf",
    ("arial", True, True): "arialbi.ttf",

    ("times new roman", False, False): "times.ttf",
    ("times new roman", True, False): "timesbd.ttf",
    ("times new roman", False, True): "timesi.ttf",
    ("times new roman", True, True): "timesbi.ttf",

    ("courier new", False, False): "cour.ttf",
    ("courier new", True, False): "courbd.ttf",
    ("courier new", False, True): "couri.ttf",
    ("courier new", True, True): "courbi.ttf",

    ("verdana", False, False): "verdana.ttf",
    ("verdana", True, False): "verdanab.ttf",
    ("verdana", False, True): "verdanai.ttf",
    ("verdana", True, True): "verdanaz.ttf",

    ("tahoma", False, False): "tahoma.ttf",
    ("tahoma", True, False): "tahomabd.ttf",

    ("trebuchet ms", False, False): "trebuc.ttf",
    ("trebuchet ms", True, False): "trebucbd.ttf",
    ("trebuchet ms", False, True): "trebucit.ttf",
    ("trebuchet ms", True, True): "trebucbi.ttf",

    ("georgia", False, False): "georgia.ttf",
    ("georgia", True, False): "georgiab.ttf",
    ("georgia", False, True): "georgiai.ttf",
    ("georgia", True, True): "georgiaz.ttf",

    ("consolas", False, False): "consola.ttf",
    ("consolas", True, False): "consolab.ttf",
    ("consolas", False, True): "consolai.ttf",
    ("consolas", True, True): "consolaz.ttf",
}


def _windows_fonts_dir() -> Path:
    """Return the Windows fonts directory."""
    windows_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    return windows_dir / "Fonts"


def _windows_user_fonts_dir() -> Path | None:
    """Per-user font install directory (Windows 10+). Many locked-down corporate machines only
    allow per-user font installs (e.g. Deloitte brand fonts), so this is checked as a fallback
    after the system-wide Fonts directory."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return None
    return Path(local_app_data) / "Microsoft" / "Windows" / "Fonts"


def _windows_cloud_fonts_dir() -> Path | None:
    """Office downloads cloud fonts (Aptos, Neue Haas Grotesk Text Pro, ...) here, not into the Fonts folder."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return None
    return Path(local_app_data) / "Microsoft" / "FontCache" / "4" / "CloudFonts"


_REGULAR_STYLES = {"regular", "normal", "roman", "book", "bold", "italic", "bold italic", "oblique",
                   "bold oblique"}


@lru_cache(maxsize=1)
def _windows_font_index() -> dict[tuple[str, bool, bool], str]:
    """(family, bold, italic) -> font file, read from the names stored in the font files themselves."""
    index: dict[tuple[str, bool, bool], tuple[int, str]] = {}
    dirs = [_windows_fonts_dir(), _windows_user_fonts_dir(), _windows_cloud_fonts_dir()]
    for folder in (d for d in dirs if d is not None and d.is_dir()):
        try:
            files = [f for f in folder.rglob("*") if f.suffix.lower() in (".ttf", ".otf", ".ttc")]
        except OSError:
            continue
        for path in files:
            try:
                family, style = ImageFont.truetype(str(path), 10).getname()
            except Exception:
                continue
            style = (style or "").strip().lower()
            key = (str(family or "").strip().lower(), "bold" in style or "black" in style or "heavy" in style,
                   "italic" in style or "oblique" in style)
            rank = 0 if style in _REGULAR_STYLES else 1        # 'Regular' before 'Light' / 'Medium' cuts
            if key[0] and (key not in index or rank < index[key][0]):
                index[key] = (rank, str(path))
    return {k: v for k, (_, v) in index.items()}


def _indexed_font_path(family: str, bold: bool, italic: bool) -> str | None:
    index = _windows_font_index()
    family_key = family.strip().lower()
    for key in ((family_key, bold, italic), (family_key, bold, False), (family_key, False, italic),
                (family_key, False, False), (family_key, True, False)):
        if key in index:
            return index[key]
    return None


def _windows_font_path(family: str, bold: bool, italic: bool) -> str | None:
    """Resolve a font file on Windows, returning None if unavailable."""
    fonts_dirs = [_windows_fonts_dir()]
    user_dir = _windows_user_fonts_dir()
    if user_dir is not None:
        fonts_dirs.append(user_dir)
    family_key = family.strip().lower()

    # First, try the exact requested family and style.
    filename = _WINDOWS_FONT_FILES.get((family_key, bold, italic))
    if filename:
        for fonts_dir in fonts_dirs:
            candidate = fonts_dir / filename
            if candidate.is_file():
                return str(candidate)

    # Any installed font with this family name (also brand / Office cloud fonts not in the table above).
    path = _indexed_font_path(family, bold, italic)
    if path:
        return path

    # Try another style of the same family before substituting the family.
    # This allows uncommon combinations such as bold italic Tahoma to work.
    style_candidates = [
        (family_key, False, False),
        (family_key, True, False),
        (family_key, False, True),
        (family_key, True, True),
    ]

    for key in style_candidates:
        filename = _WINDOWS_FONT_FILES.get(key)
        if not filename:
            continue
        for fonts_dir in fonts_dirs:
            candidate = fonts_dir / filename
            if candidate.is_file():
                if key != (family_key, bold, italic):
                    log.warning(
                        "Font variant '%s' (bold=%s, italic=%s) is unavailable; "
                        "using '%s' instead.",
                        family, bold, italic, candidate.name,
                    )
                return str(candidate)

    return None


def _fontconfig_font_path(family: str, bold: bool, italic: bool) -> tuple[str, str]:
    """Resolve a font with fontconfig on Linux/macOS.

    Returns (font path, matched family).
    """
    if shutil.which("fc-match") is None:
        raise RuntimeError(
            "fontconfig is not installed (fc-match not found on PATH). "
            "Install it (e.g. `apt-get install fontconfig`) to measure template fonts on Linux."
        )
    style_parts = []
    if bold:
        style_parts.append("Bold")
    if italic:
        style_parts.append("Italic")

    style = " ".join(style_parts) or "Regular"
    pattern = f"{family}:style={style}"

    result = subprocess.run(
        ["fc-match", "-f", "%{file}\n%{family}", pattern],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        raise RuntimeError(
            "Font lookup failed. Ensure fontconfig is installed and "
            f"fc-match is available. Details: {result.stderr.strip()}"
        )

    output = result.stdout.strip().splitlines()
    path = output[0].strip() if output else ""
    matched = output[1].strip() if len(output) > 1 else ""

    if not path or not Path(path).is_file():
        raise FileNotFoundError(
            f"Fontconfig could not find a font file for '{family}' "
            f"(style={style})."
        )

    return path, matched


# Metric-compatible open-source fonts: same advance widths as the original, so no extra width is needed.
_METRIC_TWINS = {
    "calibri": "carlito", "cambria": "caladea", "arial": "liberation sans", "helvetica": "liberation sans",
    "times new roman": "liberation serif", "courier new": "liberation mono", "arial narrow": "liberation sans narrow",
}
_SERIF = ("serif", "times", "georgia", "garamond", "cambria", "caslon", "baskerville", "minion", "palatino",
          "book antiqua", "century schoolbook", "bodoni", "didot", "charter")
_MONO = ("mono", "courier", "consolas", "code")

# (family, bold, italic) whose measurement uses a substitute that is not metric-compatible.
_SUBSTITUTED: set[tuple[str, bool, bool]] = set()


def _substitute_family(family: str) -> str:
    name = family.strip().lower()
    if any(m in name for m in _MONO):
        return "courier new"
    if "sans" not in name and any(m in name for m in _SERIF):
        return "times new roman"
    return "arial"


def substitute_width_factor() -> float:
    try:
        return max(1.0, float(os.environ.get("FONT_SUBSTITUTE_WIDTH") or 1.05))
    except ValueError:
        return 1.05


def width_factor(family: str, bold: bool = False, italic: bool = False) -> float:
    """How much wider than measured the text may render (1.0 when the real font, or a metric twin, is used)."""
    font_path(family, bold, italic)
    return substitute_width_factor() if (family, bold, italic) in _SUBSTITUTED else 1.0


@lru_cache(maxsize=512)
def font_path(family: str, bold: bool, italic: bool) -> str:
    """Resolve the requested font to a usable font file (see the module docstring for missing fonts)."""
    substitute = _substitute_family(family)
    if os.name == "nt":
        path = _windows_font_path(family, bold, italic)

        if path:
            return path

        # The family is not installed: measure with a substitute that is not narrower than most brand fonts.
        for fallback_family in (substitute, "arial", "calibri", "times new roman"):
            if fallback_family == family.strip().lower():
                continue

            fallback_path = _windows_font_path(
                fallback_family, bold, italic
            )
            if fallback_path:
                _SUBSTITUTED.add((family, bold, italic))
                log.warning(
                    "Font '%s' (bold=%s, italic=%s) is not installed; measuring with '%s' (%s) "
                    "%.0f%% wider. Install the template fonts for exact capacity.",
                    family, bold, italic, fallback_family, fallback_path,
                    (substitute_width_factor() - 1) * 100,
                )
                return fallback_path

        checked = [str(_windows_fonts_dir())]
        if _windows_user_fonts_dir() is not None:
            checked.append(str(_windows_user_fonts_dir()))
        raise FileNotFoundError(
            f"Could not find a usable font for '{family}' on Windows. "
            f"Checked font directories: {', '.join(checked)}"
        )

    # Linux/macOS: retain fontconfig-based lookup.
    path, matched = _fontconfig_font_path(family, bold, italic)
    wanted = family.strip().lower()
    twin = _METRIC_TWINS.get(wanted)
    if wanted in matched.lower() or (twin is not None and twin in matched.lower()):
        return path

    # Not installed: the same substitute as on Windows (fontconfig would pick any font, often a narrow one).
    try:
        sub_path, sub_matched = _fontconfig_font_path(substitute, bold, italic)
    except (RuntimeError, FileNotFoundError):
        sub_path, sub_matched = path, matched
    _SUBSTITUTED.add((family, bold, italic))
    log.warning(
        "Font '%s' not installed, measuring with substitute '%s' (%s) %.0f%% wider. "
        "Install the template fonts for exact capacity.",
        family, sub_matched, sub_path, (substitute_width_factor() - 1) * 100,
    )
    return sub_path


@lru_cache(maxsize=2048)
def load_font(
    family: str,
    size_pt: float,
    bold: bool,
    italic: bool,
) -> ImageFont.FreeTypeFont:
    """Load a font at the configured measurement resolution."""
    path = font_path(family, bold, italic)
    return ImageFont.truetype(
        path,
        max(1, round(size_pt * SCALE)),
    )


def text_width_pt(
    text: str,
    family: str,
    size_pt: float,
    bold: bool = False,
    italic: bool = False,
) -> float:
    """Measure text width in points."""
    return (
        load_font(family, size_pt, bold, italic).getlength(text) / SCALE
        * width_factor(family, bold, italic)
    )


def avg_char_width_pt(
    family: str,
    size_pt: float,
    bold: bool = False,
    italic: bool = False,
) -> float:
    """Estimate average character width in points."""
    return text_width_pt(_SAMPLE, family, size_pt, bold, italic) / len(_SAMPLE)


def wrap_lines(
    text: str,
    family: str,
    size_pt: float,
    width_pt: float,
    bold: bool = False,
    italic: bool = False,
) -> list[str]:
    """Greedy word wrap, splitting words longer than a line."""
    font = load_font(family, size_pt, bold, italic)
    limit = width_pt * SCALE / width_factor(family, bold, italic)

    lines: list[str] = []
    current = ""

    for word in text.split():
        candidate = f"{current} {word}".strip()

        if font.getlength(candidate) <= limit:
            current = candidate
            continue

        if current:
            lines.append(current)

        # Split words that exceed the available line width.
        while font.getlength(word) > limit and len(word) > 1:
            cut = len(word)

            while cut > 1 and font.getlength(word[:cut]) > limit:
                cut -= 1

            lines.append(word[:cut])
            word = word[cut:]

        current = word

    if current or not lines:
        lines.append(current)

    return lines


def chars_per_line(
    family: str,
    size_pt: float,
    width_pt: float,
    bold: bool = False,
) -> int:
    """Estimate how many average characters fit on one line."""
    average_width = avg_char_width_pt(family, size_pt, bold)
    return max(1, math.floor(width_pt / average_width))
