"""Defensive checks for the canonical PDF scan envelope."""

from __future__ import annotations

import pytest

from allonym.image_intake import MAX_IMAGE_SIDE
from allonym.pdf_scan_profile import (
    PdfScanImage,
    PdfScanProfileError,
    ScanMode,
    extract_scan_jpeg,
)
from tests.pdf620_fixture import make_scan_pdf

# The structural parser treats these synthetic bytes as opaque. The JPEG
# decoder has its own tests that require a complete, decodable stream.
_JPEG = b"\xff\xd8synthetic\nendstream\nxref\n%%EOF\n\xff\xd9"


@pytest.mark.parametrize("mode", ["L", "RGB"])
def test_accept_full_page_and_preserve_image_boundary(mode: ScanMode) -> None:
    data = make_scan_pdf(_JPEG, 360, 240, mode)
    result = extract_scan_jpeg(data)
    assert result == PdfScanImage(jpeg=_JPEG, width=360, height=240, mode=mode)
    assert "synthetic" not in repr(result)


@pytest.mark.parametrize(("width", "height"), [(MAX_IMAGE_SIDE, 1), (4000, 3000)])
def test_accept_dimension_boundaries(width: int, height: int) -> None:
    image = extract_scan_jpeg(make_scan_pdf(_JPEG, width, height))
    assert (image.width, image.height) == (width, height)


@pytest.mark.parametrize(("width", "height"), [(MAX_IMAGE_SIDE + 1, 1), (4000, 3001)])
def test_reject_oversized_raster_before_jpeg_decode(width: int, height: int) -> None:
    with pytest.raises(PdfScanProfileError, match="dimension limits"):
        extract_scan_jpeg(make_scan_pdf(_JPEG, width, height))


@pytest.mark.parametrize(
    ("valid", "unsupported"),
    [
        (b"%PDF-1.4", b"%PDF-1.5"),
        (b"/Count 1", b"/Count 2"),
        (b"/MediaBox [0 0 360 240]", b"/MediaBox [0 0 0360 240]"),
        (b"/MediaBox [0 0 360 240]", b"/MediaBox [0 0 360 240] /Rotate 90"),
        (b"/Contents 4 0 R", b"/Contents 4 0 R /Annots []"),
        (b"/Contents 4 0 R", b"/Contents [4 0 R 4 0 R]"),
        (b"/Scan Do\nQ", b"/Scan Do\n/Scan Do\nQ"),
        (b"/Scan Do\nQ", b"/Scan Do\nBT (Test) Tj ET\nQ"),
        (b"360 0 0 240 0 0 cm", b"360 0 0 241 0 0 cm"),
        (b"360 0 0 240 0 0 cm", b"360 0 0 240 1 0 cm"),
        (b"/Width 360", b"/Width 359"),
        (b"/DeviceRGB", b"/DeviceCMYK"),
        (b"/BitsPerComponent 8", b"/BitsPerComponent 16"),
        (b"/Filter /DCTDecode", b"/Filter [/FlateDecode /DCTDecode]"),
        (b"/Filter /DCTDecode", b"/Filter /DCTDecode /SMask 6 0 R"),
        (b"/Filter /DCTDecode", b"/Filter /DCTDecode /DecodeParms << >>"),
        (b"xref\n0 6", b"xref\n0 7"),
        (b"0000000000 65535 f", b"0000000001 65535 f"),
        (b"/Root 1 0 R", b"/Root 1 0 R /Prev 17"),
    ],
)
def test_reject_undeclared_pdf_structures(valid: bytes, unsupported: bytes) -> None:
    data = make_scan_pdf(_JPEG, 360, 240)
    assert valid in data
    with pytest.raises(PdfScanProfileError):
        extract_scan_jpeg(data.replace(valid, unsupported))


def test_reject_wrong_stream_size_and_uncovered_extra_bytes() -> None:
    data = make_scan_pdf(_JPEG, 360, 240)
    header = f"/Length {len(_JPEG)} >>".encode()
    assert header in data
    invalid = data.replace(header, f"/Length {len(_JPEG) - 1} >>".encode())
    for candidate in (
        invalid,
        b"prefix\n" + data,
        data + b"\n",
        data[:-1],
        data.replace(b"trailer\n<<", b"6 0 obj\n<< >>\nendobj\ntrailer\n<<"),
    ):
        with pytest.raises(PdfScanProfileError):
            extract_scan_jpeg(candidate)


def test_reject_empty_image() -> None:
    with pytest.raises(PdfScanProfileError, match="image declaration"):
        extract_scan_jpeg(make_scan_pdf(b"", 360, 240))


def test_xref_covers_every_object_at_its_physical_offset() -> None:
    data = make_scan_pdf(_JPEG, 360, 240)
    declared_start = int(data.rsplit(b"startxref\n", 1)[-1].splitlines()[0])
    table = data[declared_start:].splitlines(keepends=True)
    assert table[:3] == [b"xref\n", b"0 6\n", b"0000000000 65535 f \n"]
    for number, entry in enumerate(table[3:8], start=1):
        offset = int(entry.split()[0])
        assert data[offset:].startswith(f"{number} 0 obj\n".encode())
    wrong_reference = f"{int(table[3][:10]) + 1:010d} 00000 n \n".encode()
    corrupt = data[:declared_start] + data[declared_start:].replace(
        table[3], wrong_reference, 1
    )
    with pytest.raises(PdfScanProfileError, match="cross-reference"):
        extract_scan_jpeg(corrupt)
