"""Local PDF scan transcription and explicit confirmation before protection."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from allonym.image_intake import ImageInputError, _png_dimensions
from allonym.image_ocr import (
    _MAX_PNG,
    ImageOCRConfig,
    ImageReview,
    _tesseract,
    _transcript,
)
from allonym.local_document import is_local_document_path, read_local_document
from allonym.local_ocr_temp import OCRTempError, require_local_ocr_temp
from allonym.local_worker import LocalWorkerError, run_local_worker

_MAX_PDF_BYTES = 10 * 1024 * 1024
_MAX_SCAN_TRANSCRIPT = 128 * 1024
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PdfScanInputError(ValueError):
    """Scan intake or review refused with a fixed, path-free explanation."""


def is_local_scan_path(path: Path) -> bool:
    """Check both the supplied scan path and its resolved destination."""
    try:
        return _is_scan_location(path.absolute()) and _is_scan_location(path.resolve())
    except (OSError, RuntimeError, ValueError):
        return False


def _is_scan_location(path: Path) -> bool:
    if not is_local_document_path(path):
        return False
    if sys.platform == "win32":
        from ctypes import windll

        # Known local drive types: removable, fixed, optical, RAM disk.
        return windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 5, 6)
    return True


def _read_scan(path: Path) -> bytes:
    if not is_local_scan_path(path) or path.suffix.lower() not in ("", ".pdf"):
        raise PdfScanInputError("Expected a local PDF scan file.")
    return read_local_document(path, _MAX_PDF_BYTES, "PDF scan", PdfScanInputError)


def _decode_scan(data: bytes, temp_root: Path) -> bytes:
    try:
        return run_local_worker(
            [sys.executable, "-B", "-E", "-P", "-m", "allonym._pdf_scan_decode"],
            data,
            timeout=10,
            limit=_MAX_PNG,
            failure="PDF scan validation or local decoding failed.",
            workspace_prefix="allonym-pdf-scan-worker-",
            temp_root=temp_root,
        )
    except LocalWorkerError:
        raise PdfScanInputError(
            "PDF scan validation or local decoding failed."
        ) from None


def review_pdf_scan(
    path: Path,
    config: ImageOCRConfig,
    review: Callable[[ImageReview], bool],
) -> str:
    """OCR the checked raster and approve the transcript of the same snapshot."""
    if not callable(review):
        raise PdfScanInputError("Local PDF scan review is required.")
    paths = (
        config.executable, config.tessdata, config.tessdata / "eng.traineddata",
        config.tessdata / "rus.traineddata",
    )
    if not all(map(is_local_scan_path, paths)):
        raise PdfScanInputError("PDF scan OCR requires local paths.")

    try:
        temp_root = require_local_ocr_temp()
    except OCRTempError as exc:
        raise PdfScanInputError(str(exc)) from None
    snapshot = _read_scan(path)
    png = _decode_scan(snapshot, temp_root)
    if not png.startswith(_PNG_SIGNATURE):
        raise PdfScanInputError("PDF scan preview is invalid.")
    try:
        raster_size = _png_dimensions(png)
        transcript = _transcript(
            _tesseract(png, config, temp_root),
            raster_size=raster_size,
            byte_limit=_MAX_SCAN_TRANSCRIPT,
        )
    except ImageInputError:
        raise PdfScanInputError(
            "Local PDF scan OCR failed or returned uncertain text."
        ) from None

    try:
        confirmed = review(ImageReview(png, transcript))
    except Exception:
        raise PdfScanInputError("Local PDF scan review failed.") from None
    if confirmed is not True:
        raise PdfScanInputError("Local PDF scan review was not confirmed.")
    if _read_scan(path) != snapshot:
        raise PdfScanInputError("PDF scan input changed during review.")
    return transcript
