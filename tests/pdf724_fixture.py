"""Synthetic producer for testing the flat multi-page ADR-724 envelope."""

from collections.abc import Sequence

from allonym.pdf_profile import (
    _FONT_FIELDS,
    _FONT_OBJECTS,
    _HEADER,
    _PAGE_OBJECTS,
    _stream,
)
from tests.pdf598_fixture import FIXED_FONT, encode_lines


def make_paged_pdf(
    pages: Sequence[Sequence[str]], *, page_order: Sequence[int] | None = None,
    reuse_content: bool = False, extra: bytes | None = None,
) -> bytes:
    numbers = [3, *(10 + 2 * i for i in range(len(pages) - 1))]
    children = numbers if page_order is None else page_order
    kids = " ".join(f"{n} 0 R" for n in children)
    objects = [
        _PAGE_OBJECTS[0],
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
        _PAGE_OBJECTS[2],
        _stream(encode_lines(pages[0])),
        *_FONT_OBJECTS,
        _stream(FIXED_FONT.read_bytes(), fields=_FONT_FIELDS),
    ]
    for n, content in zip(numbers[1:], pages[1:], strict=True):
        target = 4 if reuse_content else n + 1
        page = _PAGE_OBJECTS[2].replace(
            b"/Contents 4 ", f"/Contents {target} ".encode(),
        )
        objects.append(page)
        objects.append(_stream(encode_lines(content)))
    if extra is not None:
        objects.append(extra)
    pdf = bytearray(_HEADER)
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{n} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = len(pdf)
    size = len(objects) + 1
    pdf.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode())
    pdf.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets))
    pdf.extend(f"trailer\n<< /Size {size} /Root 1 0 R >>\n".encode())
    pdf.extend(f"startxref\n{start}\n%%EOF\n".encode())
    return bytes(pdf)
