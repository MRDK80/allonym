"""Synthetic producer fixture for the canonical ADR-598 intake profile."""

from collections.abc import Sequence
from pathlib import Path

from allonym.pdf_profile import (
    _GLYPH_TO_CHAR,
    _MAX_GLYPHS_PER_LINE,
    _MAX_LINES,
    _TEXT_END,
    _TEXT_START,
    PdfProfileError,
    _invalid_spacing,
    _line_prefix,
    _page_bytes,
)

FIXTURE_DIR = Path(__file__).with_name("fixtures") / "pdf598"
FIXED_FONT = FIXTURE_DIR / "AllonymPilotSansMono.ttf"
SYNTHETIC_LINES = ("RU: Тестовый документ", "EN: contact case@example.test")


_CHAR_TO_GLYPH = {char: glyph for glyph, char in _GLYPH_TO_CHAR.items()}


def encode_lines(lines: Sequence[str]) -> bytes:
    """Encode the fixed layout. Used by the synthetic profile producer."""
    if not 1 <= len(lines) <= _MAX_LINES:
        raise PdfProfileError("PDF line count exceeds the profile limit.")
    operations = [_TEXT_START]
    for row, line in enumerate(lines):
        if not 1 <= len(line) <= _MAX_GLYPHS_PER_LINE or _invalid_spacing(line):
            raise PdfProfileError("PDF line length or spacing is outside the profile.")
        try:
            glyphs = "".join(f"{_CHAR_TO_GLYPH[char]:04X}" for char in line)
        except KeyError:
            raise PdfProfileError("PDF glyph is outside the profile.") from None
        operations.extend((_line_prefix(row), glyphs.encode("ascii"), b"> Tj\n"))
    operations.append(_TEXT_END)
    return b"".join(operations)


def make_digital_pdf(lines: Sequence[str] = SYNTHETIC_LINES) -> bytes:
    return _page_bytes(encode_lines(lines), FIXED_FONT.read_bytes())
