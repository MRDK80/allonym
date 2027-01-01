"""Scan decoder, bounded OCR projection, and local review binding."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

from allonym.image_ocr import ImageOCRConfig, ImageReview
from allonym.pdf_scan_ocr import PdfScanInputError, review_pdf_scan
from allonym.pdf_scan_profile import extract_scan_jpeg
from tests.pdf620_fixture import make_scan_document, make_scan_pdf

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
        *, workspace_limit: int,
    ) -> bytes:
        assert received_config is config
        assert workspace_limit == 128 * 1024 * 1024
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
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract", lambda *_args, **_kwargs: tsv,
    )
    with pytest.raises(PdfScanInputError, match="OCR failed"):
        review_pdf_scan(
            scan, config, lambda _: pytest.fail("Unsafe OCR reached review."),
        )


def test_unconfirmed_scan_refuses_even_high_reported_confidence(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract",
        lambda *_args, **_kwargs: _make_tsv(confidence=99),
    )
    with pytest.raises(PdfScanInputError, match="not confirmed"):
        review_pdf_scan(scan, config, lambda _: False)


def test_scan_rechecks_source_after_confirmation(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract", lambda *_args, **_kwargs: _make_tsv(),
    )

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
        lambda *_args, **_kwargs: pytest.fail("Rejected PDF reached OCR."),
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
        "allonym.pdf_scan_ocr.open_local_document",
        lambda *_args, **_kwargs: pytest.fail("A device path reached the file reader."),
    )
    with pytest.raises(PdfScanInputError, match="Expected a local PDF scan file"):
        review_pdf_scan(path, config, lambda _: False)


@pytest.fixture
def multipage(scan: Path, tmp_path: Path) -> Path:
    image = extract_scan_jpeg(scan.read_bytes())
    path = tmp_path / "synthetic-ten-pages.pdf"
    path.write_bytes(make_scan_document([(image.jpeg, image.width, image.height)] * 10))
    return path


def test_scan_reviews_more_than_eight_pages_with_boundaries(
    multipage: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym.pdf_scan_ocr import PdfScanReview

    calls = 0
    reviewed = []

    def recognize(*_args: object, **_kwargs: object) -> bytes:
        nonlocal calls
        calls += 1
        return _make_tsv().replace(b"example", f"page{calls}".encode())

    def confirm(review: ImageReview) -> bool:
        assert isinstance(review, PdfScanReview)
        assert review.page_count == 10
        assert calls == review.page_number
        reviewed.append(review.page_number)
        return True

    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", recognize)
    assert review_pdf_scan(multipage, config, confirm) == "\n\n".join(
        f"Письмо page{i}" for i in range(1, 11)
    )
    assert reviewed == list(range(1, 11))


def test_scan_refuses_unsupported_last_page_before_ocr(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = extract_scan_jpeg(scan.read_bytes())
    scan.write_bytes(make_scan_document(
        [(page.jpeg, page.width, page.height)] * 2, extra_page_entry=b" /Rotate 90",
    ))
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract",
        lambda *_args, **_kwargs: pytest.fail("Malformed image document reached OCR."),
    )
    with pytest.raises(PdfScanInputError):
        review_pdf_scan(scan, config, lambda _: pytest.fail("Review began."))


def test_scan_stops_after_cancelled_page(
    multipage: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def recognize(*_args: object, **_kwargs: object) -> bytes:
        nonlocal calls
        calls += 1
        return _make_tsv()

    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", recognize)
    with pytest.raises(PdfScanInputError, match="not confirmed"):
        review_pdf_scan(multipage, config, lambda _: calls < 2)
    assert calls == 2


def test_snapshot_byte_budget_refuses_before_decoding(
    multipage: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    limit = multipage.stat().st_size - 1
    monkeypatch.setattr("allonym.pdf_scan_ocr.MAX_SCAN_SNAPSHOT_BYTES", limit)
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._decode_scan",
        lambda *_args, **_kwargs: pytest.fail("Decode began."),
    )
    with pytest.raises(PdfScanInputError, match="input exceeds the byte limit"):
        review_pdf_scan(multipage, config, lambda _: pytest.fail("Review began."))


def test_scan_charges_the_whole_transcript_and_page_breaks(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = extract_scan_jpeg(scan.read_bytes())
    scan.write_bytes(make_scan_document([(page.jpeg, page.width, page.height)] * 2))
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract", lambda *_args, **_kwargs: _make_tsv(),
    )
    limit = 2 * len(_EXPECTED.encode()) + 1
    monkeypatch.setattr("allonym.pdf_scan_ocr._DEFAULT_MAX_BYTES", limit)
    reviews = []

    def confirm(review: ImageReview) -> bool:
        reviews.append(review)
        return True

    with pytest.raises(PdfScanInputError, match="transcript exceeds"):
        review_pdf_scan(scan, config, confirm)
    assert len(reviews) == 1


def test_bad_final_jpeg_after_successful_first_page(
    scan: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = extract_scan_jpeg(scan.read_bytes())
    scan.write_bytes(make_scan_document([
        (page.jpeg, page.width, page.height),
        (page.jpeg[:-8], page.width, page.height),
    ]))
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr._tesseract", lambda *_args, **_kwargs: _make_tsv(),
    )
    reviews = []

    def confirm(review: ImageReview) -> bool:
        reviews.append(review)
        return True

    with pytest.raises(PdfScanInputError, match="decoding failed"):
        review_pdf_scan(scan, config, confirm)
    assert len(reviews) == 1


def test_temp_drift_refuses_before_next_decoder(
    multipage: Path, config: ImageOCRConfig, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def recognize(*_args: object, **_kwargs: object) -> bytes:
        nonlocal calls
        calls += 1
        if calls > 1:
            pytest.fail("A changed temporary root reached the next OCR call.")
        return _make_tsv()

    def confirm(_material: ImageReview) -> bool:
        monkeypatch.setenv("TEMP", "//synthetic-host/synthetic-share")
        return True

    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", recognize)
    with pytest.raises(PdfScanInputError, match="temporary directory changed"):
        review_pdf_scan(multipage, config, confirm)
    assert calls == 1
