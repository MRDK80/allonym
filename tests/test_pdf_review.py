"""Bounded local digital PDF review before text protection."""

import io
from pathlib import Path
from typing import cast

import pytest

from allonym._pdf_worker import _render_verified
from allonym.image_review_dialog import _pdf_review_geometry
from allonym.pdf_review import PdfInputError, PdfReview, _review_packet, review_pdf
from tests.pdf598_fixture import make_digital_pdf

_LINES = ("RU: Тестовый документ", "EN: contact case@example.test")


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(make_digital_pdf(_LINES))
    return source


def test_pdf_review_compares_real_pdfium_text_and_renders_full_page(
    tmp_path: Path,
) -> None:
    pytest.importorskip("pypdfium2")
    from PIL import Image

    seen: list[PdfReview] = []

    def accept(material: PdfReview) -> bool:
        seen.append(material)
        with Image.open(io.BytesIO(material.png), formats=["PNG"]) as image:
            assert image.size == (1224, 1584)
            assert image.getextrema() != ((255, 255),) * len(image.getbands())
        return True

    transcript, _ = review_pdf(_source(tmp_path), accept)
    assert transcript == "\n".join(_LINES)
    assert len(seen) == 1
    assert "case@example.test" not in repr(seen[0])
    assert seen[0].transcript == "\n".join(_LINES)


def test_pdfium_preserves_short_lines_as_distinct_objects() -> None:
    pytest.importorskip("pypdfium2")
    assert list(_render_verified(make_digital_pdf(["A", "B", "Я"]), ["A\nB\nЯ"]))


def test_pdf_review_refuses_independent_transcript_mismatch() -> None:
    pytest.importorskip("pypdfium2")
    with pytest.raises(ValueError, match="transcript mismatch"):
        list(_render_verified(make_digital_pdf(_LINES), ["Different transcript"]))


def test_review_callback_cannot_replace_the_verified_transcript(tmp_path: Path) -> None:
    pytest.importorskip("pypdfium2")

    def confirm(material: PdfReview) -> bool:
        object.__setattr__(material, "transcript", "A different transcript")
        return True

    transcript, _ = review_pdf(_source(tmp_path), confirm)
    assert transcript == "\n".join(_LINES)


def test_pdf_review_is_bound_to_the_source_snapshot(tmp_path: Path) -> None:
    pytest.importorskip("pypdfium2")
    source = _source(tmp_path)

    def replace_while_open(_material: PdfReview) -> bool:
        source.write_bytes(make_digital_pdf(["A different source"]))
        return True

    with pytest.raises(PdfInputError, match="changed during review"):
        review_pdf(source, replace_while_open)


@pytest.mark.parametrize("reply", [False, "yes", 1])
def test_pdf_review_requires_literal_confirmation(
    tmp_path: Path, reply: object,
) -> None:
    pytest.importorskip("pypdfium2")
    with pytest.raises(PdfInputError, match="was not confirmed"):
        review_pdf(_source(tmp_path), lambda _material: cast(bool, reply))


def test_invalid_pdf_never_reaches_reviewer(tmp_path: Path) -> None:
    source = tmp_path / "private-filename.pdf"
    source.write_bytes(b"%PDF-1.4\nInvalid file.")
    with pytest.raises(PdfInputError) as caught:
        review_pdf(source, lambda _material: pytest.fail("Invalid PDF reached review."))
    assert source.name not in str(caught.value)


@pytest.mark.parametrize("packet", [b"", b"\0\0\0\1x", b"\xff\xff\xff\xff"])
def test_pdf_review_refuses_malformed_worker_packets(packet: bytes) -> None:
    with pytest.raises(PdfInputError, match="invalid review material"):
        _review_packet(packet)

@pytest.mark.parametrize(("width", "height"), [(1024, 768), (800, 600), (1920, 1080)])
def test_pdf_review_geometry_reserves_space_for_window_controls(
    width: int, height: int,
) -> None:
    size, left, top = _pdf_review_geometry(width, height).split("+")
    dialog_width, dialog_height = map(int, size.split("x"))
    assert 0 < dialog_width <= 1000
    assert 0 < dialog_height <= 640
    assert int(left) + dialog_width + 12 <= width
    assert int(top) + dialog_height + 80 <= height
