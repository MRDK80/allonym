"""Local PDF scan transcription and explicit confirmation before protection."""

from __future__ import annotations

import hashlib
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile
from typing import TYPE_CHECKING

from allonym.image_intake import ImageInputError, _png_dimensions
from allonym.image_ocr import (
    _MAX_PNG,
    _OCR_WORKSPACE_BYTES,
    ImageOCRConfig,
    ImageReview,
    _tesseract,
    _transcript,
)
from allonym.input_parser import _DEFAULT_MAX_BYTES
from allonym.local_document import is_local_document_path, open_local_document
from allonym.local_ocr_temp import OCRTempError, require_local_ocr_temp
from allonym.local_worker import LocalWorkerError, run_local_worker
from allonym.pdf_scan_profile import (
    MAX_SCAN_SNAPSHOT_BYTES,
    PdfScanProfileError,
    iter_scan_pages,
    read_scan_layout,
)

if TYPE_CHECKING:
    from allonym.pdf_scan_profile import _ScanSnapshot

_MAX_SCAN_TRANSCRIPT = 128 * 1024
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_SNAPSHOT_BLOCK_SIZE = 1024 * 1024
_INVALID_SCAN = "PDF scan validation or local decoding failed."
_TEXT_LIMIT = "PDF scan transcript exceeds the byte limit."


class PdfScanInputError(ValueError):
    """Scan intake or review refused with a fixed, path-free explanation."""


@dataclass(frozen=True)
class PdfScanReview(ImageReview):
    """Verified material for one page in a multipage PDF scan."""

    page_number: int
    page_count: int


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


def _read_scan(path: Path, snapshot: _ScanSnapshot | None = None) -> bytes:
    if not is_local_scan_path(path) or path.suffix.lower() not in ("", ".pdf"):
        raise PdfScanInputError("Expected a local PDF scan file.")
    digest = hashlib.sha256()
    size = 0
    buffer = memoryview(bytearray(_SNAPSHOT_BLOCK_SIZE))
    with open_local_document(
        path, MAX_SCAN_SNAPSHOT_BYTES, "PDF scan", PdfScanInputError,
    ) as stream:
        while length := stream.readinto(buffer):
            size += length
            if size > MAX_SCAN_SNAPSHOT_BYTES:
                raise PdfScanInputError("PDF scan input exceeds the byte limit.")
            chunk = buffer[:length]
            if snapshot is not None:
                snapshot.write(chunk)
            digest.update(chunk)
    return digest.digest()


def _decode_scan(data: bytes, temp_root: Path) -> bytes:
    try:
        return run_local_worker(
            [sys.executable, "-B", "-E", "-P", "-m", "allonym._pdf_scan_decode"],
            data,
            timeout=10,
            limit=_MAX_PNG,
            failure=_INVALID_SCAN,
            workspace_prefix="allonym-pdf-scan-worker-",
            temp_root=temp_root,
            workspace_limit=_OCR_WORKSPACE_BYTES,
        )
    except LocalWorkerError:
        raise PdfScanInputError(_INVALID_SCAN) from None


def _review_page(
    data: bytes,
    config: ImageOCRConfig,
    review: Callable[[ImageReview], bool],
    temp_root: Path,
    temp_identity: os.stat_result,
    number: int,
    count: int,
    text_budget: int,
) -> str:
    png = _decode_scan(data, temp_root)
    del data
    if not png.startswith(_PNG_SIGNATURE):
        raise PdfScanInputError("PDF scan preview is invalid.")
    _check_temp_root(temp_root, temp_identity)
    try:
        raster_size = _png_dimensions(png)
        transcript = _transcript(
            _tesseract(png, config, temp_root, workspace_limit=_OCR_WORKSPACE_BYTES),
            raster_size=raster_size,
            byte_limit=_MAX_SCAN_TRANSCRIPT,
        )
    except ImageInputError:
        raise PdfScanInputError(
            "Local PDF scan OCR failed or returned uncertain text."
        ) from None
    if len(transcript.encode("utf-8")) > text_budget:
        raise PdfScanInputError(_TEXT_LIMIT)

    material = (
        ImageReview(png, transcript) if count == 1
        else PdfScanReview(png, transcript, number, count)
    )
    try:
        confirmed = review(material)
    except Exception:
        raise PdfScanInputError("Local PDF scan review failed.") from None
    if confirmed is not True:
        raise PdfScanInputError("Local PDF scan review was not confirmed.")
    return transcript


def _check_temp_root(root: Path, identity: os.stat_result) -> None:
    try:
        current = require_local_ocr_temp()
        if current == root and os.path.samestat(current.stat(), identity):
            return
    except (OSError, OCRTempError):
        pass
    raise PdfScanInputError("PDF scan temporary directory changed during review.")


def review_pdf_scan(
    path: Path,
    config: ImageOCRConfig,
    review: Callable[[ImageReview], bool],
) -> str:
    """OCR each page and bind all confirmations to one local snapshot."""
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
        temp_identity = temp_root.stat()
    except OCRTempError as exc:
        raise PdfScanInputError(str(exc)) from None
    except OSError:
        raise PdfScanInputError(
            "PDF scan temporary directory is unavailable.",
        ) from None

    try:
        with TemporaryFile(dir=temp_root) as snapshot:
            digest = _read_scan(path, snapshot)
            layout = read_scan_layout(snapshot)
            for _ in iter_scan_pages(snapshot, layout):
                pass

            parts = []
            # Every page has nonempty text. Charge all page breaks in advance.
            remaining = _DEFAULT_MAX_BYTES - 2 * (layout.page_count - 1)
            for number, page in enumerate(iter_scan_pages(snapshot, layout), 1):
                if remaining <= 0:
                    raise PdfScanInputError(_TEXT_LIMIT)
                _check_temp_root(temp_root, temp_identity)
                transcript = _review_page(
                    page.as_single_page(snapshot), config, review, temp_root,
                    temp_identity, number, layout.page_count, remaining,
                )
                parts.append(transcript)
                remaining -= len(transcript.encode("utf-8"))
            _check_temp_root(temp_root, temp_identity)
            if _read_scan(path) != digest:
                raise PdfScanInputError("PDF scan input changed during review.")
            return "\n\n".join(parts)
    except (OSError, PdfScanProfileError):
        raise PdfScanInputError(_INVALID_SCAN) from None
