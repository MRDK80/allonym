"""Strict, byte-canonical digital text PDF input profile from ADR-598 and ADR-724."""

from __future__ import annotations

import hashlib
import re

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 8
PDF_PAGE_SIZE = (612, 792)
PDF_RENDER_SCALE = 2
PDF_PREVIEW_SIZE = (612 * PDF_RENDER_SCALE, 792 * PDF_RENDER_SCALE)
PDF_PAGE_SEPARATOR = "\n\n"

_MAX_CONTENT_BYTES = 16 * 1024
_MAX_LINES = 40
_MAX_GLYPHS_PER_LINE = 72
_FONT_BYTES = 12_284
# Public exact digest of the licensed PDF profile font fixture.
_FONT_SHA256 = (
    "5bfb7762bc7216b52078163027475bc57b2aed0753a0cbb6b2fe1953f1aa116e"  # pragma: allowlist secret  # noqa: E501
)
_HEADER = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
_END_STREAM = b"\nendstream"
_TEXT_START = b"BT\n/F1 12 Tf\n"
_TEXT_END = b"ET\n"
_CONTENT_HEADER = re.compile(rb"<< /Length ([1-9][0-9]{0,4}) >>\nstream\n")
_ENCODED_LINE = re.compile(rb"(?:[0-9A-F]{4}){1,72}")

# These are the glyph IDs in the exact pinned subset, not values from the
# document's claimed Unicode map. Empty/unmapped glyphs are outside the profile.
_CODEPOINTS = (*range(0x20, 0x7F), 0x401, *range(0x410, 0x450), 0x451)
_GLYPHS = (*range(1, 96), *range(100, 166))
_GLYPH_TO_CHAR = {
    glyph: chr(codepoint)
    for glyph, codepoint in zip(_GLYPHS, _CODEPOINTS, strict=True)
}


class PdfProfileError(ValueError):
    """The PDF is outside the profile; exceptions omit input content."""


def _object(number: int, value: bytes) -> bytes:
    return f"{number} 0 obj\n".encode("ascii") + value + b"\nendobj\n"


def _stream(data: bytes, *, fields: bytes = b"") -> bytes:
    length = str(len(data)).encode("ascii")
    return b"<< /Length " + length + fields + b" >>\nstream\n" + data + _END_STREAM


def _unicode_map() -> bytes:
    # Each range below maps one contiguous run of CIDs to consecutive Unicode
    # characters. The two isolated Russian letters Yo are separate ranges.
    return (
        b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        b"/CMapName /AllonymPilot-UCS def\n/CMapType 2 def\n"
        b"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        b"4 beginbfrange\n"
        b"<0001> <005F> <0020>\n<0064> <0064> <0401>\n"
        b"<0065> <00A4> <0410>\n<00A5> <00A5> <0451>\n"
        b"endbfrange\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend"
    )


_PAGE_OBJECTS = (
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
    b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
)
_FONT_OBJECTS = (
    b"<< /Type /Font /Subtype /Type0 /BaseFont /AllonymPilotSansMono "
    b"/Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 8 0 R >>",
    b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /AllonymPilotSansMono "
    b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
    b"/FontDescriptor 7 0 R /DW 602 /CIDToGIDMap /Identity >>",
    b"<< /Type /FontDescriptor /FontName /AllonymPilotSansMono /Flags 33 "
    b"/FontBBox [0 -236 603 929] /ItalicAngle 0 /Ascent 760 /Descent -241 "
    b"/CapHeight 729 /StemV 80 /FontFile2 9 0 R >>",
    _stream(_unicode_map()),
)
_FONT_FIELDS = f" /Length1 {_FONT_BYTES}".encode("ascii")
_FONT_HEADER = f"9 0 obj\n<< /Length {_FONT_BYTES}".encode("ascii")
_FONT_HEADER += _FONT_FIELDS + b" >>\nstream\n"
_FONT_PREFIX = b"".join(
    _object(number, value) for number, value in enumerate(_FONT_OBJECTS, start=5)
) + _FONT_HEADER
_CONTENT_END = _END_STREAM + b"\nendobj\n"


def _page_tree(count: int) -> bytes:
    numbers = (3, *range(10, 10 + 2 * (count - 1), 2))
    kids = " ".join(f"{number} 0 R" for number in numbers)
    return f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode("ascii")


def _extra_page(content_number: int) -> bytes:
    return _PAGE_OBJECTS[2].replace(
        b"/Contents 4 ", f"/Contents {content_number} ".encode("ascii"),
    )


_PAGE_PREFIXES = tuple(
    _HEADER
    + _object(1, _PAGE_OBJECTS[0])
    + _object(2, _page_tree(count))
    + _object(3, _PAGE_OBJECTS[2])
    for count in range(1, MAX_PDF_PAGES + 1)
)


def _page_bytes(content: bytes, font: bytes) -> bytes:
    """Emit the original single-page envelope."""
    return _document_bytes((content,), font)


def _document_bytes(contents: tuple[bytes, ...], font: bytes) -> bytes:
    objects = [
        _PAGE_OBJECTS[0], _page_tree(len(contents)), _PAGE_OBJECTS[2],
        _stream(contents[0]), *_FONT_OBJECTS, _stream(font, fields=_FONT_FIELDS),
    ]
    for content in contents[1:]:
        objects.extend((_extra_page(len(objects) + 2), _stream(content)))
    document = bytearray(_HEADER)
    offsets = []
    for number, value in enumerate(objects, start=1):
        offsets.append(len(document))
        document.extend(_object(number, value))
    xref_offset = len(document)
    size = len(offsets) + 1
    document.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets:
        document.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    document.extend(
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
        .encode("ascii")
    )
    return bytes(document)


def _line_prefix(row: int) -> bytes:
    # Even the last admitted baseline and longest line fit the page margins
    # with the pinned font's measured ascent, descent and 602/1000 advance.
    baseline = 756 - 18 * row
    return f"1 0 0 1 36 {baseline} Tm <".encode("ascii")


def _invalid_spacing(line: str) -> bool:
    # The independent reader collapses consecutive spaces. Refuse them
    # rather than changing the approved transcript or guessing at its display.
    return line != line.strip(" ") or "  " in line


def _decode_lines(content: bytes) -> str:
    if not content.startswith(_TEXT_START) or not content.endswith(_TEXT_END):
        raise PdfProfileError("PDF text operators are outside the profile.")
    commands = content[len(_TEXT_START):-len(_TEXT_END)].splitlines(keepends=True)
    if not 1 <= len(commands) <= _MAX_LINES:
        raise PdfProfileError("PDF line count exceeds the profile limit.")
    lines = []
    for row, command in enumerate(commands):
        prefix = _line_prefix(row)
        if not command.startswith(prefix) or not command.endswith(b"> Tj\n"):
            raise PdfProfileError("PDF text position or operator is invalid.")
        encoded = command[len(prefix):-len(b"> Tj\n")]
        if not _ENCODED_LINE.fullmatch(encoded):
            raise PdfProfileError("PDF text encoding is outside the profile.")
        try:
            line = "".join(
                _GLYPH_TO_CHAR[int(encoded[index:index + 4], 16)]
                for index in range(0, len(encoded), 4)
            )
        except KeyError:
            raise PdfProfileError("PDF glyph is outside the profile.") from None
        if _invalid_spacing(line):
            raise PdfProfileError("PDF line spacing is outside the profile.")
        lines.append(line)
    return "\n".join(lines)


def _read_content(data: bytes, offset: int, number: int) -> tuple[bytes, int]:
    label = f"{number} 0 obj\n".encode("ascii")
    if not data.startswith(label, offset):
        raise PdfProfileError("PDF content stream is outside the profile.")
    found = _CONTENT_HEADER.match(data, offset + len(label))
    if found is None:
        raise PdfProfileError("PDF content stream is outside the profile.")
    length = int(found[1])
    if length > _MAX_CONTENT_BYTES:
        raise PdfProfileError("PDF content stream exceeds the profile limit.")
    end = found.end() + length
    if not data.startswith(_CONTENT_END, end):
        raise PdfProfileError("PDF content stream has an invalid boundary.")
    return data[found.end():end], end + len(_CONTENT_END)


def validate_digital_pdf(data: bytes) -> str:
    """Validate the full canonical PDF and return the verified pages in order."""
    matched = next(
        (
            (count, len(prefix)) for count, prefix in enumerate(_PAGE_PREFIXES, 1)
            if data.startswith(prefix)
        ),
        None,
    )
    if len(data) > MAX_PDF_BYTES or matched is None:
        raise PdfProfileError("PDF header or page structure is outside the profile.")
    count, offset = matched
    first, offset = _read_content(data, offset, 4)
    if not data.startswith(_FONT_PREFIX, offset):
        raise PdfProfileError("PDF resource structure is outside the profile.")
    font_start = offset + len(_FONT_PREFIX)
    font_end = font_start + _FONT_BYTES
    font = data[font_start:font_end]
    if hashlib.sha256(font).hexdigest() != _FONT_SHA256:
        raise PdfProfileError("PDF font does not match the pinned resource.")
    if not data.startswith(_CONTENT_END, font_end):
        raise PdfProfileError("PDF font stream has an invalid boundary.")
    offset = font_end + len(_CONTENT_END)
    contents = [first]
    for number in range(10, 10 + (count - 1) * 2, 2):
        label = _object(number, _extra_page(number + 1))
        if not data.startswith(label, offset):
            raise PdfProfileError("PDF page does not match the ordered profile.")
        content, offset = _read_content(data, offset + len(label), number + 1)
        contents.append(content)

    # Rebuild all object offsets and the trailer to reject any extra or missing
    # bytes, even content unreferenced by the canonical page list.
    if _document_bytes(tuple(contents), font) != data:
        raise PdfProfileError("PDF object coverage or cross-reference is invalid.")
    return PDF_PAGE_SEPARATOR.join(_decode_lines(content) for content in contents)
