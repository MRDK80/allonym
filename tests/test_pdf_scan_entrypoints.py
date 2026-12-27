"""CLI and Library API coverage at the local PDF scan review boundary."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from allonym import DetectionError, GatewayConfig, PrivacyGateway
from allonym.image_ocr import ImageOCRConfig, ImageReview
from allonym.pdf_scan_ocr import PdfScanInputError
from tests.conftest import run_cli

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
