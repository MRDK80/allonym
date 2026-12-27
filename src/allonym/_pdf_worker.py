"""Strict digital PDF check and independent local extraction/rendering worker."""

from __future__ import annotations

import sys
from importlib import import_module
from importlib.metadata import version
from io import BytesIO

from allonym.pdf_profile import MAX_PDF_BYTES, PDF_PAGE_SIZE, validate_digital_pdf
from allonym.pdf_review import (
    _LENGTH_BYTES,
    _MAX_PNG_BYTES,
    _MAX_TRANSCRIPT_BYTES,
)

_PDFIUM_VERSION = "5.13.0"
_PILLOW_VERSION = "13.0.0"
_RENDER_SCALE = 2


def _render_verified(data: bytes, expected: str) -> bytes:
    if (
        version("pypdfium2") != _PDFIUM_VERSION
        or version("Pillow") != _PILLOW_VERSION
    ):
        raise ValueError("Unpinned PDF preview dependencies.")

    pypdfium2 = import_module("pypdfium2")

    with pypdfium2.PdfDocument(data) as document:
        if len(document) != 1:
            raise ValueError("Independent PDF page count mismatch.")
        page = document[0]
        if page.get_size() != PDF_PAGE_SIZE:
            raise ValueError("Independent PDF page size mismatch.")
        text_page = page.get_textpage()
        try:
            # One PDFium text object per positioned line. Whole-page extractors
            # can merge short adjacent lines even when each object is legible.
            width, height = PDF_PAGE_SIZE
            previous_bottom: float = height
            lines: list[str] = []
            for item in page.get_objects(textpage=text_page):
                if not isinstance(item, pypdfium2.PdfTextObj):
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

        preview = page.render(scale=_RENDER_SCALE, may_draw_forms=False)
        try:
            with preview.to_pil() as image:
                if image.size != (width * _RENDER_SCALE, height * _RENDER_SCALE):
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


def main() -> int:
    try:
        data = sys.stdin.buffer.read(MAX_PDF_BYTES + 1)
        if not 0 < len(data) <= MAX_PDF_BYTES:
            return 1
        transcript = validate_digital_pdf(data)
        encoded = transcript.encode("utf-8")
        if not 0 < len(encoded) <= _MAX_TRANSCRIPT_BYTES:
            return 1
        png = _render_verified(data, transcript)
        sys.stdout.buffer.write(len(encoded).to_bytes(_LENGTH_BYTES, "big"))
        sys.stdout.buffer.write(encoded)
        sys.stdout.buffer.write(png)
    except Exception:  # noqa: BLE001 - Private worker never returns raw diagnostics.
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
