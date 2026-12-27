"""Synthetic coverage of the PDF scan JPEG boundary."""

from __future__ import annotations

from io import BytesIO

import pytest

from allonym._pdf_scan_decode import _validate_baseline, decode_pdf_scan
from allonym.pdf_scan_profile import ScanMode
from tests.pdf620_fixture import make_scan_pdf

_SIZE = (81, 65)


def _encode_jpeg(mode: ScanMode, /, **options: object) -> bytes:
    pytest.importorskip("PIL")
    from PIL import Image

    color = (173, 68, 210) if mode == "RGB" else 173
    with Image.new(mode, _SIZE, color) as image, BytesIO() as data:
        image.save(data, "JPEG", **options)
        return data.getvalue()


@pytest.mark.parametrize("mode", ["L", "RGB"])
def test_scan_pdf_decodes_to_rgb_png(mode: ScanMode) -> None:
    jpeg = _encode_jpeg(mode)
    from PIL import Image

    png = decode_pdf_scan(make_scan_pdf(jpeg, *_SIZE, mode))
    with Image.open(BytesIO(png)) as preview, Image.open(BytesIO(jpeg)) as source:
        assert preview.format == "PNG"
        assert preview.mode == "RGB"
        assert preview.size == _SIZE
        assert preview.info == {}
        with source.convert("RGB") as expected:
            assert preview.tobytes() == expected.tobytes()


@pytest.mark.parametrize(
    "options",
    [{"subsampling": 0, "restart_marker_blocks": 1}, {"optimize": True}],
)
def test_complete_baseline_with_alternate_tables(options: dict[str, object]) -> None:
    _validate_baseline(_encode_jpeg("RGB", **options), _SIZE, "RGB")


@pytest.mark.parametrize(
    "options",
    [
        {"progressive": True},
        {"comment": b"synthetic metadata"},
        {"icc_profile": b"synthetic"},
    ],
)
def test_reject_jpeg_outside_baseline_profile(options: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        _validate_baseline(_encode_jpeg("RGB", **options), _SIZE, "RGB")


@pytest.mark.parametrize(("size", "mode"), [((80, 65), "RGB"), (_SIZE, "L")])
def test_reject_conflicting_raster_metadata(size: tuple[int, int], mode: str) -> None:
    with pytest.raises(ValueError):
        _validate_baseline(_encode_jpeg("RGB"), size, mode)


def test_reject_incomplete_entropy_with_eoi() -> None:
    jpeg = _encode_jpeg("RGB")
    length_at = jpeg.index(b"\xff\xda") + 2
    start = length_at + int.from_bytes(jpeg[length_at : length_at + 2])
    with pytest.raises(ValueError):
        _validate_baseline(jpeg[: start + 5] + jpeg[-2:], _SIZE, "RGB")


def test_reject_bytes_past_the_raster() -> None:
    jpeg = _encode_jpeg("RGB")
    with pytest.raises(ValueError):
        _validate_baseline(jpeg + b"synthetic", _SIZE, "RGB")
    with pytest.raises(ValueError):
        _validate_baseline(jpeg[:-2] + b"\x00" + jpeg[-2:], _SIZE, "RGB")
