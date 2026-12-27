"""Scan decoder, bounded OCR projection, and local review binding."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from allonym.image_ocr import ImageOCRConfig, ImageReview
from allonym.pdf_scan_ocr import PdfScanInputError, review_pdf_scan
from tests.pdf620_fixture import make_scan_pdf

_FIELDS = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
    "left\ttop\twidth\theight\tconf\ttext"
)
_EXPECTED = "Письмо example"


def _make_tsv(left: int = 2, confidence: int = 85, page: int = 1) -> bytes:
    return (
        _FIELDS + "\n"
        f"5\t{page}\t1\t1\t1\t1\t{left}\t2\t10\t9\t{confidence}\tПисьмо\n"
        "5\t1\t1\t1\t1\t2\t13\t2\t10\t9\t85\texample\n"
    ).encode()


@pytest.fixture
def scan(tmp_path: Path) -> Path:
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw

    jpeg = io.BytesIO()
    with Image.new("RGB", (48, 24), "white") as image:
        ImageDraw.Draw(image).rectangle((2, 2, 23, 12), fill="black")
        image.save(jpeg, format="JPEG", progressive=False, quality=95)
    path = tmp_path / "synthetic.pdf"
    path.write_bytes(make_scan_pdf(jpeg.getvalue(), 48, 24, "RGB"))
    return path


@pytest.fixture
def config(tmp_path: Path) -> ImageOCRConfig:
    digest = "0" * 64
    return ImageOCRConfig(
        tmp_path / "ocr.exe", tmp_path, digest, digest, digest,
    )


def test_confirmed_scan_shows_exactly_the_raster_sent_to_ocr(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[bytes] = []

    def recognize(
        png: bytes, received_config: ImageOCRConfig, temp_root: Path,
    ) -> bytes:
        assert received_config is config
        seen.append(png)
        return _make_tsv()

    def compare(material: ImageReview) -> bool:
        assert material.png is seen[0]
        assert material.transcript == _EXPECTED
        assert _EXPECTED not in repr(material)
        return True

    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", recognize)
    assert review_pdf_scan(scan, config, compare) == _EXPECTED


@pytest.mark.parametrize(
    "tsv", [
        _make_tsv(left=-1),
        _make_tsv(left=42),
        _make_tsv(page=2),
        _make_tsv(confidence=69),
        _make_tsv().replace(b"5\t1\t1\t1\t1\t2", b"5\t1\t1\t1\t1\t1"),
        _make_tsv().replace(b"5\t1\t1\t1\t1\t2", b"4\t1\t1\t1\t1\t2"),
        (_FIELDS + "\n").encode(),
    ],
)
def test_scan_refuses_bad_locations_uncertainty_or_empty_transcript(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch, tsv: bytes,
) -> None:
    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", lambda *_args: tsv)
    with pytest.raises(PdfScanInputError, match="OCR failed"):
        review_pdf_scan(
            scan, config, lambda _: pytest.fail("Unsafe OCR reached review."),
        )


def test_unconfirmed_scan_refuses_even_high_reported_confidence(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract", lambda *_args: _make_tsv(confidence=99),
    )
    with pytest.raises(PdfScanInputError, match="not confirmed"):
        review_pdf_scan(scan, config, lambda _: False)


def test_scan_rechecks_source_after_confirmation(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", lambda *_args: _make_tsv())

    def changed(_material: ImageReview) -> bool:
        scan.write_bytes(scan.read_bytes() + b"\n")
        return True

    with pytest.raises(PdfScanInputError, match="changed during review"):
        review_pdf_scan(scan, config, changed)


def test_scan_refuses_unsupported_pdf_before_ocr(
    tmp_path: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "private-source.pdf"
    path.write_bytes(b"%PDF-1.4\nUnsupported page.")
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract",
        lambda *_args: pytest.fail("Rejected PDF reached OCR."),
    )
    with pytest.raises(PdfScanInputError) as caught:
        review_pdf_scan(
            path, config, lambda _: pytest.fail("Rejected PDF reached review."),
        )
    assert path.name not in str(caught.value)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux device link")
def test_scan_refuses_path_resolving_to_device(
    tmp_path: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "device.pdf"
    path.symlink_to("/dev/null")
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr.read_local_document",
        lambda *_args: pytest.fail("A device path reached the file reader."),
    )
    with pytest.raises(PdfScanInputError, match="Expected a local PDF scan file"):
        review_pdf_scan(path, config, lambda _: False)
