"""Local PDF input, bounded preview worker, and explicit transcript confirmation."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from allonym.local_document import is_local_document_path, read_local_document
from allonym.local_ocr_temp import OCRTempError, require_local_ocr_temp
from allonym.local_worker import LocalWorkerError, run_local_worker
from allonym.pdf_profile import MAX_PDF_BYTES

_MAX_TRANSCRIPT_BYTES = 128 * 1024
_MAX_PNG_BYTES = 8 * 1024 * 1024
_LENGTH_BYTES = 4
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PdfInputError(ValueError):
    """PDF intake refused with a fixed, path-free explanation."""


@dataclass(frozen=True, slots=True)
class PdfReview:
    """Sensitive in-memory material for the trusted local reviewer."""

    png: bytes = field(repr=False)
    transcript: str = field(repr=False)


def _read_pdf(path: Path) -> bytes:
    if not is_local_document_path(path) or path.suffix.lower() not in ("", ".pdf"):
        raise PdfInputError("Expected a local digital PDF file.")
    return read_local_document(path, MAX_PDF_BYTES, "PDF", PdfInputError)


def _review_packet(packet: bytes) -> PdfReview:
    length = int.from_bytes(packet[:_LENGTH_BYTES], "big")
    split = _LENGTH_BYTES + length
    png = packet[split:]
    if (
        not 0 < length <= _MAX_TRANSCRIPT_BYTES
        or not 33 <= len(png) <= _MAX_PNG_BYTES
        or not png.startswith(_PNG_SIGNATURE)
        or png[8:16] != b"\0\0\0\rIHDR"
    ):
        raise PdfInputError("Local PDF worker returned invalid review material.")
    width = int.from_bytes(png[16:20], "big")
    height = int.from_bytes(png[20:24], "big")
    if not (0 < width <= 4096 and 0 < height <= 4096 and width * height <= 12_000_000):
        raise PdfInputError("Local PDF preview exceeds the dimension limits.")
    try:
        transcript = packet[_LENGTH_BYTES:split].decode("utf-8")
    except UnicodeError:
        raise PdfInputError(
            "Local PDF worker returned invalid review material."
        ) from None
    if not transcript.strip():
        raise PdfInputError("Local PDF review transcript is empty.")
    return PdfReview(png, transcript)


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
            limit=_LENGTH_BYTES + _MAX_TRANSCRIPT_BYTES + _MAX_PNG_BYTES,
            failure="Digital PDF validation or local preview failed.",
            workspace_prefix="allonym-pdf-worker-",
            temp_root=temp_root,
        )
    except LocalWorkerError:
        raise PdfInputError(
            "Digital PDF validation or local preview failed."
        ) from None
    material = _review_packet(packet)
    transcript = material.transcript
    try:
        confirmed = review(material)
    except Exception:
        raise PdfInputError("Local PDF review failed.") from None
    if confirmed is not True:
        raise PdfInputError("Local PDF review was not confirmed.")
    if _read_pdf(path) != snapshot:
        raise PdfInputError("PDF input changed during review.")
    return transcript, temp_root
