"""Digital PDF page coverage and whole-document review acceptance."""

from __future__ import annotations

import io
from pathlib import Path
from struct import pack

import pytest

from allonym import DetectionError, GatewayConfig, PrivacyGateway
from allonym.pdf_profile import PdfProfileError, validate_digital_pdf
from allonym.pdf_review import PdfInputError, PdfReview, review_pdf
from tests.conftest import run_cli
from tests.pdf724_fixture import make_paged_pdf

_PAGES = [
    ("RU: Тестовый документ", "EN: case@example.test"),
    ("EN: Second page", "RU: Тестовый документ"),
    ("RU: Третья страница", "EN: Closing line"),
]
_TRANSCRIPT = "\n\n".join("\n".join(lines) for lines in _PAGES)


def _round_trip_pages(count: int) -> list[tuple[str, ...]]:
    return [_PAGES[0], *(_PAGES[1:] * count)[:count - 1]]


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(make_paged_pdf(_PAGES))
    return source


def test_strict_parser_preserves_page_boundaries() -> None:
    assert validate_digital_pdf(make_paged_pdf(_PAGES)) == _TRANSCRIPT


def test_exact_eight_page_boundary() -> None:
    pages = [("Я" * 72,) * 40] * 8
    expected = "\n\n".join("\n".join(lines) for lines in pages)
    assert validate_digital_pdf(make_paged_pdf(pages)) == expected
    with pytest.raises(PdfProfileError):
        validate_digital_pdf(make_paged_pdf([*pages, pages[-1]]))


@pytest.mark.parametrize("data", [
    make_paged_pdf(_PAGES, page_order=[3, 12, 10]),
    make_paged_pdf(_PAGES, page_order=[3, 10, 10]),
    make_paged_pdf(_PAGES, page_order=[3, 10]),
    make_paged_pdf(_PAGES, reuse_content=True),
    make_paged_pdf(_PAGES, extra=b"null"),
    make_paged_pdf(_PAGES).replace(b"/Count 3", b"/Count 2"),
    make_paged_pdf(_PAGES).replace(b"0000000015 00000 n", b"0000000016 00000 n", 1),
])
def test_bad_structure_refused(data: bytes) -> None:
    with pytest.raises(PdfProfileError):
        validate_digital_pdf(data)


def test_pdfium_reviews_eight_dense_pages(tmp_path: Path) -> None:
    pytest.importorskip("pypdfium2")
    from PIL import Image

    # Eight distinct pages, with 40 full-width rows near the maximum UTF-8 size.
    texts = [(chr(0x410 + i) * 36 + "Я" * 36,) * 40 for i in range(8)]
    source = tmp_path / "dense.pdf"
    source.write_bytes(make_paged_pdf(texts))
    seen: list[PdfReview] = []

    def review(page: PdfReview) -> bool:
        with Image.open(io.BytesIO(page.png), formats=["PNG"]) as image:
            assert image.size == (1224, 1584)
        seen.append(page)
        return True

    value, _ = review_pdf(source, review)
    assert value == "\n\n".join("\n".join(lines) for lines in texts)
    assert [page.page_number for page in seen] == list(range(1, 9))
    assert {page.page_count for page in seen} == {8}
    assert len({page.png for page in seen}) == 8


@pytest.mark.parametrize(
    "problem", ["truncated", "missing PNG body", "text budget", "preview budget"],
)
def test_worker_packet_is_checked_before_first_review(
    problem: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    Image = pytest.importorskip("PIL.Image")
    output = io.BytesIO()
    with Image.new("RGB", (1224, 1584)) as image:
        image.save(output, format="PNG")
    png = output.getvalue()
    frame = pack(">II", 4, len(png)) + b"Text" + png
    packet = b"\x02" + frame + frame
    if problem == "truncated":
        packet = packet[:-1]
    elif problem == "missing PNG body":
        packet = b"\x02" + frame + pack(">II", 4, 33) + b"Text" + png[:33]
    elif problem == "text budget":
        monkeypatch.setattr("allonym.pdf_review._MAX_TRANSCRIPT_BYTES", 9)
    else:
        monkeypatch.setattr("allonym.pdf_review._MAX_PNG_BYTES", 2 * len(png) - 1)
    monkeypatch.setattr("allonym.pdf_review.run_local_worker", lambda *a, **k: packet)
    seen: list[PdfReview] = []

    def review(page: PdfReview) -> bool:
        seen.append(page)
        return True

    with pytest.raises(PdfInputError, match="invalid review material"):
        review_pdf(_source(tmp_path), review)
    assert seen == []


def test_late_source_change_refused(tmp_path: Path) -> None:
    pytest.importorskip("pypdfium2")
    source = _source(tmp_path)

    def review(page: PdfReview) -> bool:
        if page.page_number == 3:
            source.write_bytes(make_paged_pdf(_PAGES[:2]))
        return True

    with pytest.raises(PdfInputError, match="changed during review"):
        review_pdf(source, review)


@pytest.fixture()
def pdf_gateway(
    tmp_path: Path, signing_profile: Path, fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> PrivacyGateway:
    pytest.importorskip("pypdfium2")
    monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    return PrivacyGateway(GatewayConfig(
        signing_profile_dir=signing_profile, workspace_dir=tmp_path / "work",
    ))


@pytest.mark.parametrize("count", [2, 8])
def test_library_round_trip_preserves_page_break(
    count: int, pdf_gateway: PrivacyGateway, tmp_path: Path,
) -> None:
    pages = _round_trip_pages(count)
    source = tmp_path / "roundtrip.pdf"
    source.write_bytes(make_paged_pdf(pages))
    seen: list[int] = []

    def review(page: PdfReview) -> bool:
        original = "\n".join(pages[page.page_number - 1])
        assert original == page.transcript and page.page_count == count
        seen.append(page.page_number)
        # The callback cannot rewrite the already captured verified transcript.
        object.__setattr__(page, "transcript", "Changed outside worker")
        return True

    prepared = pdf_gateway.prepare_pdf(source, review=review)
    try:
        original = "\n\n".join("\n".join(lines) for lines in pages)
        assert prepared.text == original.replace("case@example.test", "[EMAIL_1]")
        assert seen == list(range(1, count + 1))
        restored = pdf_gateway.restore(prepared.text, context=prepared.context)
        assert restored.text == original
    finally:
        pdf_gateway.discard(prepared.context)


@pytest.mark.parametrize("entry", ["cli", "library"])
def test_cancel_on_second_page_leaves_no_artifacts(
    entry: str, pdf_gateway: PrivacyGateway, tmp_path: Path, signing_profile: Path,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[int] = []

    def review(page: PdfReview) -> bool:
        seen.append(page.page_number)
        return page.page_number == 1

    source = _source(tmp_path)
    artifacts = tmp_path / "artifacts"
    if entry == "cli":
        monkeypatch.setattr("allonym.image_review_dialog.confirm_pdf_review", review)
        assert run_cli(
            "prepare-pdf", str(source), "--out", str(artifacts),
            "--signing-profile", str(signing_profile),
        ) == 3
        assert source.name not in capsys.readouterr().err
    else:
        with pytest.raises(DetectionError, match="was not confirmed") as error:
            pdf_gateway.prepare_pdf(source, review=review)
        assert error.value.status == "BLOCKED"
    assert seen == [1, 2]
    assert not artifacts.exists() and not (tmp_path / "work").exists()


@pytest.mark.parametrize("count", [2, 8])
def test_cli_round_trip_preserves_page_break(
    count: int, pdf_gateway: PrivacyGateway, tmp_path: Path, signing_profile: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int] = []

    def review(page: PdfReview) -> bool:
        seen.append(page.page_number)
        return True

    monkeypatch.setattr("allonym.image_review_dialog.confirm_pdf_review", review)
    pages = _round_trip_pages(count)
    source = tmp_path / "roundtrip.pdf"
    source.write_bytes(make_paged_pdf(pages))
    expected = "\n\n".join("\n".join(lines) for lines in pages)
    artifacts = tmp_path / "artifacts"
    auth = ("--signing-profile", str(signing_profile))
    assert run_cli(
        "prepare-pdf", str(source), "--out", str(artifacts), *auth,
    ) == 0
    assert seen == list(range(1, count + 1))
    assert {path.name for path in artifacts.iterdir()} == {
        "prompt.txt", "manifest.json", "route.json.sig", "route.json",
    }
    prompt = artifacts / "prompt.txt"
    assert prompt.read_bytes().decode() == expected.replace(
        "case@example.test", "[EMAIL_1]",
    )
    restored = tmp_path / "restored.txt"
    assert run_cli(
        "restore", str(prompt), "--route", str(artifacts / "route.json"),
        "--out", str(restored), *auth,
    ) == 0
    assert restored.read_bytes().decode() == expected
