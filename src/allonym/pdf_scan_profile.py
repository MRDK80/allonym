"""Validate the byte-canonical PDF scan envelopes from ADR-620 and ADR-737."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import accumulate
from typing import TYPE_CHECKING, Literal

from allonym.image_intake import MAX_IMAGE_PIXELS, MAX_IMAGE_SIDE
from allonym.pdf_profile import _HEADER, MAX_PDF_BYTES, _object, _stream

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import Protocol

    class _ScanSnapshot(Protocol):
        """File operations shared by POSIX and Windows temporary snapshots."""

        def read(self, size: int, /) -> bytes: ...
        def seek(self, offset: int, whence: int = 0, /) -> int: ...
        def tell(self) -> int: ...
        def write(self, data: memoryview, /) -> int: ...

MAX_SCAN_SNAPSHOT_BYTES = 64 * 1024 * 1024
_CATALOG = _object(1, b"<< /Type /Catalog /Pages 2 0 R >>")
_PAGES = _object(2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
_PREFIX = _HEADER + _CATALOG + _PAGES
_PAGE_PREFIX = b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 "
_PREFIX_THROUGH_BOX = _PREFIX + _PAGE_PREFIX
_PAGE_SIZE = re.compile(rb"([1-9][0-9]{0,3}) ([1-9][0-9]{0,3})\] ")
_IMAGE_HEADER = re.compile(
    rb"/(DeviceGray|DeviceRGB) /BitsPerComponent 8 /Filter /DCTDecode "
    rb"/Length ([1-9][0-9]{0,7}) >>\nstream\n"
)
_END_IMAGE = b"\nendstream\nendobj\n"
_TRAILER = re.compile(
    rb"trailer\n<< /Size ([1-9][0-9]{0,7}) /Root 1 0 R >>\n"
    rb"startxref\n([1-9][0-9]{0,7})\n%%EOF\n\Z"
)
_INVALID_SCAN = "PDF scan structure or cross-reference is invalid."
_XREF_ENTRY_BYTES = 20
ScanMode = Literal["L", "RGB"]


class PdfScanProfileError(ValueError):
    """The PDF scan is outside the profile; errors omit input content."""


@dataclass(frozen=True)
class PdfScanImage:
    """An opaque JPEG stream and its checked PDF declarations."""

    jpeg: bytes = field(repr=False)
    width: int
    height: int
    mode: ScanMode


def _page_start(number: int) -> bytes:
    return f"{number} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ".encode()


def _page_objects(number: int, width: int, height: int) -> tuple[bytes, bytes, bytes]:
    page = (
        _page_start(number)
        + (
            f"{width} {height}] /Resources << /XObject << /Scan {number + 2} 0 R >> >> "
            f"/Contents {number + 1} 0 R >>\nendobj\n"
        ).encode()
    )
    # The page box and matrix use the same dimensions, with no repositioning,
    # rotation, or clipping. The JPEG fills the page without changing aspect.
    commands = f"q\n{width} 0 0 {height} 0 0 cm\n/Scan Do\nQ".encode("ascii")
    contents = _object(number + 1, _stream(commands))
    image = (
        f"{number + 2} 0 obj\n<< /Type /XObject /Subtype /Image /Width {width} "
        f"/Height {height} /ColorSpace ".encode()
    )
    return page, contents, image


def _scan_prefix(width: int, height: int) -> tuple[bytes, tuple[int, ...]]:
    page, contents, image = _page_objects(3, width, height)
    objects = (
        len(_HEADER),
        len(_CATALOG),
        len(_PAGES),
        len(page),
        len(contents),
    )
    return _PREFIX + page + contents + image, tuple(accumulate(objects))


def _scan_suffix(offsets: tuple[int, ...], image_end: int) -> bytes:
    xref_offset = image_end + len(_END_IMAGE)
    xref = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    return _END_IMAGE + (
        f"xref\n0 6\n0000000000 65535 f \n{xref}"
        f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")


def extract_scan_jpeg(data: bytes) -> PdfScanImage:
    """Return the sole JPEG after checking page dimensions and full byte coverage."""
    if len(data) > MAX_PDF_BYTES or not data.startswith(_PREFIX_THROUGH_BOX):
        raise PdfScanProfileError("PDF scan header or page structure is invalid.")
    page = _PAGE_SIZE.match(data, len(_PREFIX_THROUGH_BOX))
    if page is None:
        raise PdfScanProfileError("PDF scan page dimensions are invalid.")
    width, height = int(page[1]), int(page[2])
    if max(width, height) > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
        raise PdfScanProfileError("PDF scan exceeds the dimension limits.")

    prefix, offsets = _scan_prefix(width, height)
    if not data.startswith(prefix):
        raise PdfScanProfileError("PDF scan page contents are outside the profile.")
    image = _IMAGE_HEADER.match(data, len(prefix))
    if image is None:
        raise PdfScanProfileError("PDF scan image declaration is outside the profile.")
    image_end = image.end() + int(image[2])
    suffix = _scan_suffix(offsets, image_end)
    # Check the tail at the exact declared stream boundary without copying the
    # input or looking for PDF delimiters inside the binary JPEG.
    if len(data) != image_end + len(suffix) or not data.startswith(suffix, image_end):
        raise PdfScanProfileError(
            "PDF scan stream boundary or cross-reference is invalid."
        )
    mode: ScanMode = "L" if image[1] == b"DeviceGray" else "RGB"
    return PdfScanImage(
        jpeg=data[image.end():image_end], width=width, height=height, mode=mode,
    )


@dataclass(frozen=True, slots=True)
class ScanLayout:
    page_count: int
    first_page: int
    xref: int
    entries: int


@dataclass(frozen=True, slots=True)
class ScanPage:
    jpeg_offset: int
    jpeg_size: int
    width: int
    height: int
    mode: ScanMode

    def as_single_page(self, source: _ScanSnapshot) -> bytes:
        """Use the existing independently validated one-page decoder."""
        prefix, offsets = _scan_prefix(self.width, self.height)
        header = _jpeg_header(self.jpeg_size, self.mode)
        source.seek(self.jpeg_offset)
        jpeg = source.read(self.jpeg_size)
        if len(jpeg) != self.jpeg_size:
            raise PdfScanProfileError(_INVALID_SCAN)
        jpeg_end = len(prefix) + len(header) + len(jpeg)
        return b"".join((prefix, header, jpeg, _scan_suffix(offsets, jpeg_end)))


def _jpeg_header(size: int, mode: ScanMode) -> bytes:
    color = "DeviceGray" if mode == "L" else "DeviceRGB"
    return (
        f"/{color} /BitsPerComponent 8 /Filter /DCTDecode /Length {size} >>\nstream\n"
    ).encode()


def _expect(source: _ScanSnapshot, expected: bytes) -> None:
    if source.read(len(expected)) != expected:
        raise PdfScanProfileError(_INVALID_SCAN)


def _check_xref(source: _ScanSnapshot, entries: int, number: int, offset: int) -> None:
    position = source.tell()
    source.seek(entries + (number - 1) * _XREF_ENTRY_BYTES)
    _expect(source, f"{offset:010d} 00000 n \n".encode())
    source.seek(position)


def read_scan_layout(source: _ScanSnapshot) -> ScanLayout:
    """Read the fixed trailer and stream the flat page list without storing it."""
    size = source.seek(0, 2)
    if not 0 < size <= MAX_SCAN_SNAPSHOT_BYTES:
        raise PdfScanProfileError(_INVALID_SCAN)
    tail = max(0, size - 96)
    source.seek(tail)
    footer = _TRAILER.search(source.read(96))
    if footer is None:
        raise PdfScanProfileError(_INVALID_SCAN)
    count, xref = int(footer[1]), int(footer[2])
    pages, extra = divmod(count - 3, 3)
    header = f"xref\n0 {count}\n0000000000 65535 f \n".encode()
    entries = xref + len(header)
    trailer_offset = entries + (count - 1) * _XREF_ENTRY_BYTES
    if pages < 1 or extra or trailer_offset != tail + footer.start():
        raise PdfScanProfileError(_INVALID_SCAN)
    source.seek(xref)
    _expect(source, header)
    source.seek(0)
    _expect(source, _HEADER)
    _check_xref(source, entries, 1, source.tell())
    _expect(source, _CATALOG)
    _check_xref(source, entries, 2, source.tell())
    _expect(source, b"2 0 obj\n<< /Type /Pages /Kids [")
    for index in range(pages):
        gap = b"" if index == 0 else b" "
        _expect(source, gap + f"{3 + index * 3} 0 R".encode())
    _expect(source, f"] /Count {pages} >>\nendobj\n".encode())
    return ScanLayout(pages, source.tell(), xref, entries)


def iter_scan_pages(source: _ScanSnapshot, layout: ScanLayout) -> Iterator[ScanPage]:
    """Check page triples in physical order without retaining a page index."""
    offset = layout.first_page
    for index in range(layout.page_count):
        number = 3 + index * 3
        source.seek(offset)
        _check_xref(source, layout.entries, number, offset)
        _expect(source, _page_start(number))
        dimensions = _PAGE_SIZE.match(source.read(16))
        if dimensions is None:
            raise PdfScanProfileError(_INVALID_SCAN)
        width, height = int(dimensions[1]), int(dimensions[2])
        if max(width, height) > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
            raise PdfScanProfileError("PDF scan exceeds the dimension limits.")

        page, contents, image = _page_objects(number, width, height)
        source.seek(offset)
        _expect(source, page)
        _check_xref(source, layout.entries, number + 1, source.tell())
        _expect(source, contents)
        _check_xref(source, layout.entries, number + 2, source.tell())
        _expect(source, image)
        declaration = source.tell()
        header = _IMAGE_HEADER.match(source.read(100))
        if header is None:
            raise PdfScanProfileError(_INVALID_SCAN)
        mode: ScanMode = "L" if header[1] == b"DeviceGray" else "RGB"
        jpeg_size = int(header[2])
        prefix, offsets = _scan_prefix(width, height)
        jpeg_end = len(prefix) + len(_jpeg_header(jpeg_size, mode)) + jpeg_size
        if jpeg_end + len(_scan_suffix(offsets, jpeg_end)) > MAX_PDF_BYTES:
            raise PdfScanProfileError("PDF scan page exceeds the byte limit.")
        jpeg_offset = declaration + header.end()
        source.seek(jpeg_offset + jpeg_size)
        _expect(source, _END_IMAGE)
        offset = source.tell()
        if offset > layout.xref:
            raise PdfScanProfileError(_INVALID_SCAN)
        yield ScanPage(jpeg_offset, jpeg_size, width, height, mode)
    if offset != layout.xref:
        raise PdfScanProfileError(_INVALID_SCAN)
