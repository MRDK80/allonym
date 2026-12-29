"""Digital PDF TEMP policy at the CLI and Library API boundaries."""

import tempfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from allonym import DetectionError, GatewayConfig, PrivacyGateway, pdf_review
from allonym.local_worker import run_local_worker
from allonym.pdf_review import PdfReview
from tests.conftest import run_cli
from tests.pdf598_fixture import make_digital_pdf

_NETWORK = "//synthetic-host/synthetic-share"
_LINES = ("RU: Проверочный текст", "EN: contact case@example.test")
_PROTECTED = "RU: Проверочный текст\nEN: contact [EMAIL_1]"


@pytest.fixture
def local_pdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    root = tmp_path / "pdf-temp"
    root.mkdir()
    for name in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.setenv(name, str(root))
    monkeypatch.setattr(tempfile, "tempdir", None)
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(make_digital_pdf(_LINES))
    return source, root.resolve()


@pytest.fixture(params=("explicit-network", "cached-network", "unverified-root"))
def unchecked_temp(
    local_pdf: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> str:
    _, root = local_pdf
    if request.param == "cached-network":
        monkeypatch.setattr(tempfile, "tempdir", _NETWORK)
        return _NETWORK
    value = str(root / "absent") if request.param == "unverified-root" else _NETWORK
    monkeypatch.setenv("TEMP", value)
    return value


@pytest.mark.parametrize("entrypoint", ("cli", "api"))
def test_pdf_refuses_unchecked_temp_before_source_or_worker(
    entrypoint: str, unchecked_temp: str, local_pdf: tuple[Path, Path],
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, root = local_pdf
    output = tmp_path / "output"
    for name in ("_read_pdf", "run_local_worker"):
        monkeypatch.setattr(
            pdf_review, name,
            Mock(side_effect=AssertionError(f"Unchecked TEMP reached {name}")),
        )
    reviewer = Mock(side_effect=AssertionError("Unchecked TEMP reached review"))
    if entrypoint == "cli":
        monkeypatch.setattr("allonym.image_review_dialog.confirm_pdf_review", reviewer)
        assert run_cli("prepare-pdf", str(source), "--out", str(output)) == 3
        response = capsys.readouterr()
        assert response.out == ""
        assert "BLOCKED:" in response.err
        diagnostic = response.err
    else:
        gateway = PrivacyGateway(GatewayConfig(workspace_dir=output))
        with pytest.raises(DetectionError) as error:
            gateway.prepare_pdf(source, review=reviewer)
        assert error.value.status == "BLOCKED"
        diagnostic = str(error.value)
    assert "verified local temporary directory" in diagnostic
    assert unchecked_temp not in diagnostic
    assert str(source) not in diagnostic
    reviewer.assert_not_called()
    assert not output.exists()
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("entrypoint", ("cli", "api"))
@pytest.mark.parametrize("confirmed", (False, True), ids=("cancel", "confirm"))
def test_pdf_uses_checked_worker_root_and_preserves_review(
    entrypoint: str, confirmed: bool, local_pdf: tuple[Path, Path],
    signing_profile: Path, fernet_key: bytes, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    source, root = local_pdf
    events = Mock()
    events.read.side_effect = pdf_review._read_pdf
    events.worker.side_effect = run_local_worker
    monkeypatch.setattr(pdf_review, "_read_pdf", events.read)
    monkeypatch.setattr(pdf_review, "run_local_worker", events.worker)
    output = tmp_path / "output"

    def review(material: PdfReview) -> bool:
        assert material.transcript == "\n".join(_LINES)
        assert material.png.startswith(b"\x89PNG\r\n\x1a\n")
        assert not output.exists()
        return confirmed

    events.review.side_effect = review
    if entrypoint == "cli":
        monkeypatch.setattr(
            "allonym.image_review_dialog.confirm_pdf_review", events.review,
        )
        monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
        assert run_cli(
            "prepare-pdf", str(source), "--out", str(output),
            "--signing-profile", str(signing_profile),
        ) == (0 if confirmed else 3)
        captured = capsys.readouterr()
        if confirmed:
            assert (output / "prompt.txt").read_bytes().decode("utf-8") == _PROTECTED
        else:
            assert "review was not confirmed" in captured.err
            assert captured.out == ""
    else:
        gateway = PrivacyGateway(GatewayConfig(signing_profile_dir=signing_profile))
        monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
        if confirmed:
            prepared = gateway.prepare_pdf(source, review=events.review)
            try:
                assert prepared.text == _PROTECTED
                assert prepared.context._base_dir == root
            finally:
                gateway.discard(prepared.context)
        else:
            with pytest.raises(
                DetectionError, match="review was not confirmed",
            ) as error:
                gateway.prepare_pdf(source, review=events.review)
            assert error.value.status == "BLOCKED"
    if not confirmed:
        assert not output.exists()
    ordered = ["read", "worker", "review"]
    if confirmed:
        ordered.append("read")
    assert [call[0] for call in events.mock_calls] == ordered
    assert list(root.iterdir()) == []
    assert events.worker.call_args.kwargs.get("temp_root") == root
