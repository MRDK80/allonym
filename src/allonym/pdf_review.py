"""Local PDF input, bounded preview worker, and explicit transcript confirmation."""

from __future__ import annotations

import io
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from struct import Struct
from struct import error as StructError

from allonym.local_document import is_local_document_path, read_local_document
from allonym.local_ocr_temp import OCRTempError, require_local_ocr_temp
from allonym.local_worker import LocalWorkerError, run_local_worker
from allonym.pdf_profile import (
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    PDF_PAGE_SEPARATOR,
    PDF_PREVIEW_SIZE,
)

_MAX_TRANSCRIPT_BYTES = 128 * 1024
_MAX_PNG_BYTES = 8 * 1024 * 1024
_PAGE_HEADER = Struct(">II")
_MAX_PACKET_BYTES = (
    1 + MAX_PDF_PAGES * _PAGE_HEADER.size + _MAX_TRANSCRIPT_BYTES + _MAX_PNG_BYTES
)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_INVALID_PACKET = "Local PDF worker returned invalid review material."


class PdfInputError(ValueError):
    """PDF intake refused with a fixed, path-free explanation."""


@dataclass(frozen=True, slots=True)
class PdfReview:
    """Sensitive in-memory material for the trusted local reviewer."""

    png: bytes = field(repr=False)
    transcript: str = field(repr=False)
    page_number: int = 1
    page_count: int = 1


def _read_pdf(path: Path) -> bytes:
    if not is_local_document_path(path) or path.suffix.lower() not in ("", ".pdf"):
        raise PdfInputError("Expected a local digital PDF file.")
    return read_local_document(path, MAX_PDF_BYTES, "PDF", PdfInputError)


def _validate_preview(png: bytes) -> None:
    if not png.startswith(_PNG_SIGNATURE + b"\0\0\0\rIHDR"):
        raise PdfInputError(_INVALID_PACKET)
    dimensions = (
        int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big"),
    )
    if dimensions != PDF_PREVIEW_SIZE:
        raise PdfInputError("Local PDF preview has unexpected dimensions.")
    try:
        from PIL import Image

        with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
            image.verify()
        with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
            image.load()
    except (ImportError, OSError, SyntaxError, StructError, ValueError):
        raise PdfInputError(_INVALID_PACKET) from None


def _review_packet(packet: bytes) -> tuple[PdfReview, ...]:
    if not packet or not 1 <= packet[0] <= MAX_PDF_PAGES:
        raise PdfInputError(_INVALID_PACKET)
    count = packet[0]
    offset = 1
    text_bytes = (count - 1) * len(PDF_PAGE_SEPARATOR)
    preview_bytes = 0
    reviews = []
    for number in range(1, count + 1):
        if len(packet) - offset < _PAGE_HEADER.size:
            raise PdfInputError(_INVALID_PACKET)
        length, size = _PAGE_HEADER.unpack_from(packet, offset)
        text_bytes += length
        preview_bytes += size
        offset += _PAGE_HEADER.size
        split = offset + length
        end = split + size
        if (
            not length or size < 33 or end > len(packet)
            or text_bytes > _MAX_TRANSCRIPT_BYTES or preview_bytes > _MAX_PNG_BYTES
        ):
            raise PdfInputError(_INVALID_PACKET)
        png = packet[split:end]
        _validate_preview(png)
        try:
            transcript = packet[offset:split].decode("utf-8")
        except UnicodeError:
            raise PdfInputError(_INVALID_PACKET) from None
        if (
            not transcript.strip() or transcript.startswith("\n")
            or transcript.endswith("\n") or PDF_PAGE_SEPARATOR in transcript
        ):
            raise PdfInputError(_INVALID_PACKET)
        reviews.append(PdfReview(png, transcript, number, count))
        offset = end
    if offset != len(packet):
        raise PdfInputError(_INVALID_PACKET)
    return tuple(reviews)


def review_pdf(path: Path, review: Callable[[PdfReview], bool]) -> tuple[str, Path]:
    """Return the confirmed transcript and the verified local temporary root."""
    if not callable(review):
        raise PdfInputError("Local PDF review is required.")
    try:
        temp_root = require_local_ocr_temp()
    except OCRTempError:
        raise PdfInputError(
            "Digital PDF requires a verified local temporary directory."
        ) from None
    snapshot = _read_pdf(path)
    try:
        packet = run_local_worker(
            [sys.executable, "-B", "-E", "-P", "-m", "allonym._pdf_worker"],
            snapshot,
            timeout=10,
            limit=_MAX_PACKET_BYTES,
            failure="Digital PDF validation or local preview failed.",
            workspace_prefix="allonym-pdf-worker-",
            temp_root=temp_root,
        )
    except LocalWorkerError:
        raise PdfInputError(
            "Digital PDF validation or local preview failed."
        ) from None
    materials = _review_packet(packet)
    # Capture the verified projection before passing any page to the caller.
    transcript = PDF_PAGE_SEPARATOR.join(page.transcript for page in materials)
    del packet
    for page in materials:
        try:
            confirmed = review(page)
        except Exception:
            raise PdfInputError("Local PDF review failed.") from None
        if confirmed is not True:
            raise PdfInputError("Local PDF review was not confirmed.")
    if _read_pdf(path) != snapshot:
        raise PdfInputError("PDF input changed during review.")
    return transcript, temp_root
