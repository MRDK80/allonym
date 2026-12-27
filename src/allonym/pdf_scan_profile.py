"""Validate the byte-canonical one-image PDF envelope from ADR-620."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import accumulate
from typing import Literal

from allonym.image_intake import MAX_IMAGE_PIXELS, MAX_IMAGE_SIDE
from allonym.pdf_profile import _HEADER, MAX_PDF_BYTES, _object, _stream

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


def _scan_prefix(width: int, height: int) -> tuple[bytes, tuple[int, ...]]:
    page = (
        _PAGE_PREFIX + f"{width} {height}] ".encode("ascii")
        + b"/Resources << /XObject << /Scan 5 0 R >> >> /Contents 4 0 R >>\nendobj\n"
    )
    # The page box and matrix use the same dimensions, with no repositioning,
    # rotation, or clipping. The JPEG fills the page without changing aspect.
    commands = f"q\n{width} 0 0 {height} 0 0 cm\n/Scan Do\nQ".encode("ascii")
    contents = _object(4, _stream(commands))
    prefix = (
        _PREFIX + page + contents
        + f"5 0 obj\n<< /Type /XObject /Subtype /Image /Width {width} "
        f"/Height {height} /ColorSpace ".encode("ascii")
    )
    objects = (
        len(_HEADER),
        len(_CATALOG),
        len(_PAGES),
        len(page),
        len(contents),
    )
    return prefix, tuple(accumulate(objects))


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
