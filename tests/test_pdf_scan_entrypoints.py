"""CLI and Library API coverage at the local PDF scan review boundary."""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from allonym import DetectionError, GatewayConfig, PdfScanReview, PrivacyGateway
from allonym.image_ocr import ImageOCRConfig, ImageReview
from allonym.pdf_scan_ocr import PdfScanInputError
from tests.conftest import run_cli
from tests.pdf620_fixture import make_scan_document

_SOURCE = "RU: Публичный текст\nEN: contact case@example.test"
_PROTECTED = "RU: Публичный текст\nEN: contact [EMAIL_1]"
_FILENAME = "synthetic-private-scan.pdf"
_NETWORK = "//synthetic-host/synthetic-share"


@pytest.fixture()
def ocr_config(tmp_path: Path) -> ImageOCRConfig:
    digest = "0" * 64
    return ImageOCRConfig(tmp_path / "engine.exe", tmp_path, digest, digest, digest)


@pytest.fixture()
def ocr_json(ocr_config: ImageOCRConfig, tmp_path: Path) -> Path:
    path = tmp_path / "ocr.json"
    path.write_text(
        json.dumps(
            {
                "executable": str(ocr_config.executable),
                "tessdata": str(ocr_config.tessdata),
                "executable_sha256": ocr_config.executable_sha256,
                "eng_sha256": ocr_config.eng_sha256,
                "rus_sha256": ocr_config.rus_sha256,
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture()
def synthetic_review(
    monkeypatch: pytest.MonkeyPatch, ocr_config: ImageOCRConfig
) -> None:
    def review_pdf_scan(
        path: Path, config: ImageOCRConfig, review: Callable[[ImageReview], bool]
    ) -> str:
        assert path.name == _FILENAME
        assert config == ocr_config
        snapshot = ImageReview(png=b"synthetic raster", transcript=_SOURCE)
        if review(snapshot) is not True:
            raise PdfScanInputError("Local PDF scan review was not confirmed.")
        return snapshot.transcript

    monkeypatch.setattr("allonym.pdf_scan_ocr.review_pdf_scan", review_pdf_scan)


@pytest.fixture()
def gateway(
    tmp_path: Path,
    signing_profile: Path,
    fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> PrivacyGateway:
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    return PrivacyGateway(
        GatewayConfig(
            signing_profile_dir=signing_profile, workspace_dir=tmp_path / "work"
        )
    )


@pytest.mark.usefixtures("synthetic_review")
def test_scan_api_prepares_and_restores_only_signed_text(
    gateway: PrivacyGateway, ocr_config: ImageOCRConfig, tmp_path: Path
) -> None:
    def confirm(snapshot: ImageReview) -> bool:
        assert snapshot.png == b"synthetic raster"
        assert snapshot.transcript == _SOURCE
        return True

    prepared = gateway.prepare_pdf_scan(
        tmp_path / _FILENAME, config=ocr_config, review=confirm
    )
    try:
        assert prepared.text == _PROTECTED
        route = json.loads(prepared.context._route_path.read_bytes())
        assert route["source_ref"] == "local:pdf-scan"
        assert "document_format" not in route
        assert _FILENAME not in json.dumps(route)
        assert not list((tmp_path / "work").rglob("*.pdf"))
        assert gateway.restore(prepared.text, context=prepared.context).text == _SOURCE
    finally:
        gateway.discard(prepared.context)


@pytest.mark.usefixtures("synthetic_review")
def test_scan_api_veto_leaves_no_workspace(
    gateway: PrivacyGateway, ocr_config: ImageOCRConfig, tmp_path: Path
) -> None:
    with pytest.raises(DetectionError, match="review was not confirmed"):
        gateway.prepare_pdf_scan(
            tmp_path / _FILENAME, config=ocr_config, review=lambda _: False
        )
    assert not (tmp_path / "work").exists()


@pytest.mark.usefixtures("synthetic_review")
def test_scan_cli_publishes_only_text_route_without_overwrite(
    tmp_path: Path,
    ocr_json: Path,
    signing_profile: Path,
    fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "allonym.image_review_dialog.confirm_pdf_scan_review", lambda _: True
    )
    monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
    out = tmp_path / "artifacts"
    args = (
        "prepare-pdf-scan",
        str(tmp_path / _FILENAME),
        "--ocr-config",
        str(ocr_json),
        "--out",
        str(out),
        "--signing-profile",
        str(signing_profile),
    )
    assert run_cli(*args) == 0
    captured = capsys.readouterr()
    assert "Review the full protected text locally" in captured.out
    assert _SOURCE not in captured.out + captured.err
    assert _FILENAME not in captured.out + captured.err
    files = {path.name: path.read_bytes() for path in out.iterdir()}
    assert files.keys() == {
        "prompt.txt",
        "manifest.json",
        "route.json",
        "route.json.sig",
    }
    assert files["prompt.txt"].decode("utf-8") == _PROTECTED
    assert json.loads(files["route.json"])["source_ref"] == "local:pdf-scan"

    assert run_cli(*args) == 3
    assert {path.name: path.read_bytes() for path in out.iterdir()} == files


@pytest.mark.usefixtures("synthetic_review")
def test_scan_cli_cancel_leaves_no_output(
    tmp_path: Path, ocr_json: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "allonym.image_review_dialog.confirm_pdf_scan_review", lambda _: False
    )
    out = tmp_path / "artifacts"
    assert (
        run_cli(
            "prepare-pdf-scan",
            str(tmp_path / _FILENAME),
            "--ocr-config",
            str(ocr_json),
            "--out",
            str(out),
        )
        == 3
    )
    assert not out.exists()


def test_scan_cli_rejects_nonlocal_config_before_opening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unexpected(_path: Path) -> ImageOCRConfig:
        pytest.fail("A nonlocal OCR configuration reached the reader")

    monkeypatch.setattr("allonym.image_ocr.load_ocr_config", unexpected)
    source = tmp_path / _FILENAME
    assert run_cli("prepare-pdf-scan", str(source), "--ocr-config", _NETWORK) == 3
    captured = capsys.readouterr()
    assert "requires local paths" in captured.err
    assert _NETWORK not in captured.err
    assert str(source) not in captured.err


@pytest.mark.parametrize("entry", ["cli", "api"])
@pytest.mark.parametrize("cancel", [False, True])
def test_multipage_scan_signed_round_trip_and_late_cancel(
    entry: str, cancel: bool, gateway: PrivacyGateway, ocr_json: Path,
    ocr_config: ImageOCRConfig, tmp_path: Path, signing_profile: Path,
    fernet_key: bytes, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw

    encoded = io.BytesIO()
    with Image.new("RGB", (192, 96), "white") as image:
        ImageDraw.Draw(image).rectangle((2, 2, 120, 12), fill="black")
        image.save(encoded, format="JPEG")
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(make_scan_document([(encoded.getvalue(), 192, 96)] * 9))
    out = tmp_path / "scan-output"
    recognized = 0
    reviewed = []

    def recognize(*_args: object, **_kwargs: object) -> bytes:
        nonlocal recognized
        recognized += 1
        return (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
            "left\ttop\twidth\theight\tconf\ttext\n"
            "5\t1\t1\t1\t1\t1\t2\t2\t12\t9\t99\tПисьмо\n"
            f"5\t1\t1\t1\t1\t2\t20\t2\t90\t9\t99\tcase{recognized}@example.test\n"
        ).encode()

    def confirm(review: ImageReview) -> bool:
        assert isinstance(review, PdfScanReview)
        assert review.page_number == recognized and review.page_count == 9
        reviewed.append(review.page_number)
        return not (cancel and review.page_number == 3)

    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", recognize)
    original = "\n\n".join(f"Письмо case{i}@example.test" for i in range(1, 10))
    protected = "\n\n".join(f"Письмо [EMAIL_{i}]" for i in range(1, 10))
    if entry == "cli":
        monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
        monkeypatch.setattr(
            "allonym.image_review_dialog.confirm_pdf_scan_review", confirm,
        )
        auth = ("--signing-profile", str(signing_profile))
        assert run_cli(
            "prepare-pdf-scan", str(source), "--ocr-config", str(ocr_json),
            "--out", str(out), *auth,
        ) == (3 if cancel else 0)
        if cancel:
            assert not out.exists()
        else:
            prompt = out / "prompt.txt"
            restored = tmp_path / "restored.txt"
            assert sorted(prompt.read_bytes().decode().split("\n\n")) == sorted(
                protected.split("\n\n"),
            )
            assert run_cli(
                "restore", str(prompt), "--route", str(out / "route.json"),
                "--out", str(restored), *auth,
            ) == 0
            assert restored.read_bytes().decode() == original
    elif cancel:
        with pytest.raises(DetectionError, match="not confirmed") as error:
            gateway.prepare_pdf_scan(source, config=ocr_config, review=confirm)
        assert error.value.status == "BLOCKED"
        assert not (tmp_path / "work").exists()
    else:
        prepared = gateway.prepare_pdf_scan(source, config=ocr_config, review=confirm)
        try:
            assert sorted(prepared.text.split("\n\n")) == sorted(
                protected.split("\n\n"),
            )
            restored_payload = gateway.restore(prepared.text, context=prepared.context)
            assert restored_payload.text == original
        finally:
            gateway.discard(prepared.context)
    assert reviewed == list(range(1, 4 if cancel else 10))
    assert recognized == len(reviewed)


def test_scan_refuses_protected_text_that_exceeds_restore_budget(
    gateway: PrivacyGateway, ocr_config: ImageOCRConfig, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = "a@b.test"
    monkeypatch.setattr("allonym.pipeline._DEFAULT_MAX_BYTES", len(original))
    monkeypatch.setattr(
        "allonym.pdf_scan_ocr.review_pdf_scan", lambda *_args: original,
    )
    with pytest.raises(DetectionError) as error:
        gateway.prepare_pdf_scan(
            tmp_path / "synthetic.pdf", config=ocr_config, review=lambda _: True,
        )
    assert error.value.status == "BLOCKED"
    assert not list((tmp_path / "work").iterdir())
