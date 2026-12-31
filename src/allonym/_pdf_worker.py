"""Strict digital PDF check and independent local extraction/rendering worker."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from importlib import import_module
from importlib.metadata import version
from io import BytesIO
from types import ModuleType
from typing import Any

from allonym.pdf_profile import (
    MAX_PDF_BYTES,
    PDF_PAGE_SEPARATOR,
    PDF_PAGE_SIZE,
    PDF_PREVIEW_SIZE,
    PDF_RENDER_SCALE,
    validate_digital_pdf,
)
from allonym.pdf_review import _MAX_PNG_BYTES, _MAX_TRANSCRIPT_BYTES, _PAGE_HEADER

_PDFIUM_VERSION = "5.13.0"
_PILLOW_VERSION = "13.0.0"


def _render_page(page: Any, expected: str, pdfium: ModuleType) -> bytes:
    if page.get_size() != PDF_PAGE_SIZE:
        raise ValueError("Independent PDF page size mismatch.")
    text_page = page.get_textpage()
    try:
        # Keep each positioned line separate. Whole-page extraction can merge lines.
        width, height = PDF_PAGE_SIZE
        previous_bottom: float = height
        lines: list[str] = []
        for item in page.get_objects(textpage=text_page):
            if not isinstance(item, pdfium.PdfTextObj):
                raise ValueError("Unexpected independent PDF page object.")
            left, bottom, right, top = item.get_bounds()
            if not (
                0 <= left < right <= width and 0 <= bottom < top < previous_bottom
            ):
                raise ValueError("Independent PDF line geometry mismatch.")
            previous_bottom = bottom
            extracted = item.extract()
            if not isinstance(extracted, str) or not extracted:
                raise ValueError("Independent PDF returned an empty line.")
            lines.append(extracted)
        if "\n".join(lines) != expected:
            raise ValueError("Independent PDF transcript mismatch.")
    finally:
        text_page.close()

    preview = page.render(scale=PDF_RENDER_SCALE, may_draw_forms=False)
    try:
        with preview.to_pil() as image:
            if image.size != PDF_PREVIEW_SIZE:
                raise ValueError("Independent PDF raster size mismatch.")
            if image.convert("L").getextrema() in ((255, 255), (0, 0)):
                raise ValueError("Independent PDF raster is blank.")
            png = BytesIO()
            image.save(png, format="PNG")
            raster = png.getvalue()
    finally:
        preview.close()
    if not 0 < len(raster) <= _MAX_PNG_BYTES:
        raise ValueError("PDF preview exceeds the output limit.")
    return raster


def _render_verified(data: bytes, expected: list[str]) -> Iterator[bytes]:
    if (
        version("pypdfium2") != _PDFIUM_VERSION
        or version("Pillow") != _PILLOW_VERSION
    ):
        raise ValueError("Unpinned PDF preview dependencies.")

    pdfium = import_module("pypdfium2")
    with pdfium.PdfDocument(data) as document:
        if len(document) != len(expected):
            raise ValueError("Independent PDF page count mismatch.")
        for index, transcript in enumerate(expected):
            page = document[index]
            try:
                yield _render_page(page, transcript, pdfium)
            finally:
                page.close()


def main() -> int:
    try:
        data = sys.stdin.buffer.read(MAX_PDF_BYTES + 1)
        if not 0 < len(data) <= MAX_PDF_BYTES:
            return 1
        transcript = validate_digital_pdf(data)
        if not 0 < len(transcript.encode("utf-8")) <= _MAX_TRANSCRIPT_BYTES:
            return 1
        pages = transcript.split(PDF_PAGE_SEPARATOR)
        output = sys.stdout.buffer
        output.write(bytes((len(pages),)))
        png_bytes = 0
        for text, png in zip(pages, _render_verified(data, pages), strict=True):
            png_bytes += len(png)
            if png_bytes > _MAX_PNG_BYTES:
                return 1
            encoded = text.encode("utf-8")
            output.write(_PAGE_HEADER.pack(len(encoded), len(png)))
            output.write(encoded)
            output.write(png)
    except Exception:  # noqa: BLE001 - Private worker never returns raw diagnostics.
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
