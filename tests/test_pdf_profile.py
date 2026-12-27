"""Contract coverage for the canonical ADR-598 PDF intake envelope."""

from collections.abc import Callable

import pytest

from allonym.pdf_profile import (
    MAX_PDF_BYTES,
    PdfProfileError,
    _page_bytes,
    validate_digital_pdf,
)
from tests.pdf598_fixture import (
    FIXED_FONT,
    SYNTHETIC_LINES,
    encode_lines,
    make_digital_pdf,
)


def test_canonical_page_returns_verified_ru_en_transcript() -> None:
    assert validate_digital_pdf(make_digital_pdf()) == "\n".join(SYNTHETIC_LINES)


def test_pilot_layout_accepts_boundary_lines_and_maximum_width() -> None:
    lines = ("Ёё",) + ("O" * 72,) * 39
    assert validate_digital_pdf(make_digital_pdf(lines)) == "\n".join(lines)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda data: b"extra\n" + data, id="prefix"),
        pytest.param(lambda data: data + b"\n", id="suffix"),
        pytest.param(lambda data: data[:-1], id="truncated"),
        pytest.param(
            lambda data: data.replace(b"0000000015 00000 n", b"0000000016 00000 n", 1),
            id="xref-offset",
        ),
        pytest.param(
            lambda data: data.replace(b"[0 0 612 792]", b"[0 0 612 790]", 1),
            id="page-geometry",
        ),
        pytest.param(
            lambda data: data.replace(
                b"<0064> <0064> <0401>", b"<0064> <0064> <0041>", 1
            ),
            id="unverified-character-map",
        ),
    ],
)
def test_profile_refuses_inexact_envelope(change: Callable[[bytes], bytes]) -> None:
    source = make_digital_pdf()
    changed = change(source)
    assert changed != source
    with pytest.raises(PdfProfileError):
        validate_digital_pdf(changed)


def test_profile_refuses_changed_font_bytes_in_otherwise_exact_envelope() -> None:
    font = FIXED_FONT.read_bytes()
    changed = bytes([font[0] ^ 1]) + font[1:]
    with pytest.raises(PdfProfileError, match="pinned resource"):
        validate_digital_pdf(_page_bytes(encode_lines(SYNTHETIC_LINES), changed))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (b"756 Tm", b"758 Tm"),
        (b"/F1 12 Tf", b"/F1 13 Tf"),
        (b"/F1 12 Tf", b"/F1 12 Tf\n1 Tr"),
        (b"<0022", b"<FFFF"),
        (b"<0022", b"<00010022"),
        (b"<002200010023>", b"<0022000100010023>"),
        (b"<002200010023>", b"<0001>"),
        (b"003E> Tj", b"003E0001> Tj"),
    ],
)
def test_profile_refuses_unsupported_text_even_with_valid_offsets(
    before: bytes, after: bytes
) -> None:
    source = encode_lines(("A B", "]"))
    changed = source.replace(before, after, 1)
    assert changed != source
    with pytest.raises(PdfProfileError):
        validate_digital_pdf(_page_bytes(changed, FIXED_FONT.read_bytes()))


def test_profile_checks_input_size() -> None:
    with pytest.raises(PdfProfileError):
        validate_digital_pdf(b"0" * (MAX_PDF_BYTES + 1))
