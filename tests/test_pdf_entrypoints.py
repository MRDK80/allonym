"""Public PDF entrypoints with the worker boundary stubbed for CLI/API checks."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from allonym import (
    ConfigurationError,
    DetectionError,
    GatewayConfig,
    PrivacyGateway,
    pipeline,
)
from allonym.models import ProcessingStatus
from allonym.pdf_review import PdfInputError, PdfReview
from allonym.routing import RoutingConfig
from tests.conftest import run_cli

_SOURCE = "RU: Публичный текст\nEN: contact case@example.test"
_PROTECTED = "RU: Публичный текст\nEN: contact [EMAIL_1]"
_NETWORK = "//synthetic-host/synthetic-share"


@pytest.fixture(autouse=True)
def synthetic_pdf_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    def review_pdf(
        path: Path, review: Callable[[PdfReview], bool],
    ) -> tuple[str, Path]:
        assert path.name == "synthetic-private-source.pdf"
        snapshot = PdfReview(png=b"synthetic raster", transcript=_SOURCE)
        if review(snapshot) is not True:
            raise PdfInputError("Local PDF review was not confirmed.")
        return snapshot.transcript, path.parent

    monkeypatch.setattr("allonym.pdf_review.review_pdf", review_pdf)


@pytest.fixture()
def pdf_gateway(
    tmp_path: Path,
    signing_profile: Path,
    fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> PrivacyGateway:
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    return PrivacyGateway(
        GatewayConfig(
            signing_profile_dir=signing_profile,
            workspace_dir=tmp_path / "work",
        )
    )


def test_library_pdf_returns_only_protected_text_and_signed_context(
    pdf_gateway: PrivacyGateway,
    tmp_path: Path,
) -> None:
    def review(snapshot: PdfReview) -> bool:
        assert snapshot.png == b"synthetic raster"
        assert snapshot.transcript == _SOURCE
        assert _SOURCE not in repr(snapshot)
        return True

    source = tmp_path / "synthetic-private-source.pdf"
    prepared = pdf_gateway.prepare_pdf(source, review=review)
    try:
        assert prepared.text == _PROTECTED
        route = json.loads(prepared.context._route_path.read_bytes())
        assert route["source_ref"] == "local:pdf"
        assert "document_format" not in route
        assert not list((tmp_path / "work").rglob("*.pdf"))
        assert (
            pdf_gateway.restore(prepared.text, context=prepared.context).text == _SOURCE
        )
    finally:
        pdf_gateway.discard(prepared.context)


def test_refused_pdf_review_never_creates_artifacts(
    pdf_gateway: PrivacyGateway,
    tmp_path: Path,
) -> None:
    with pytest.raises(DetectionError, match="review was not confirmed"):
        pdf_gateway.prepare_pdf(
            tmp_path / "synthetic-private-source.pdf", review=lambda _: False
        )
    assert not (tmp_path / "work").exists()


def test_pdf_cli_completes_only_text_route(
    tmp_path: Path,
    signing_profile: Path,
    fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        "allonym.image_review_dialog.confirm_pdf_review", lambda _: True
    )
    monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    source = tmp_path / "synthetic-private-source.pdf"
    out = tmp_path / "artifacts"
    auth = ("--signing-profile", str(signing_profile))

    assert run_cli("prepare-pdf", str(source), "--out", str(out), *auth) == 0
    captured = capsys.readouterr()
    assert "Review the full protected text locally" in captured.out
    assert str(tmp_path) not in captured.out
    assert _SOURCE not in captured.out + captured.err
    prompt = out / "prompt.txt"
    route = out / "route.json"
    assert prompt.read_bytes().decode("utf-8") == _PROTECTED
    assert json.loads(route.read_bytes())["source_ref"] == "local:pdf"
    assert {path.name for path in out.iterdir()} == {
        "prompt.txt",
        "manifest.json",
        "route.json",
        "route.json.sig",
    }

    restored = tmp_path / "restored.txt"
    assert (
        run_cli(
            "restore", str(prompt), "--route", str(route), "--out", str(restored), *auth
        )
        == 0
    )
    assert restored.read_bytes().decode("utf-8") == _SOURCE


@pytest.mark.parametrize(
    "option", ["--out", "--routing", "--config", "--signing-profile"]
)
def test_pdf_cli_rejects_explicit_network_paths_before_reading(
    option: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def unexpected(*_args: object) -> str:
        pytest.fail("A nonlocal configuration reached input review")

    monkeypatch.setattr("allonym.pdf_review.review_pdf", unexpected)
    source = tmp_path / "synthetic-private-source.pdf"
    assert run_cli("prepare-pdf", str(source), option, _NETWORK) == 3
    captured = capsys.readouterr()
    assert "requires local paths" in captured.err
    assert _NETWORK not in captured.err
    assert str(source) not in captured.err


def test_pdf_library_rejects_nonlocal_workspace(tmp_path: Path) -> None:
    gateway = PrivacyGateway(GatewayConfig(workspace_dir=Path(_NETWORK)))
    with pytest.raises(ConfigurationError, match="requires local paths"):
        gateway.prepare_pdf(
            tmp_path / "synthetic-private-source.pdf", review=lambda _: True
        )


def test_pdf_cli_rolls_back_own_files_on_concurrent_publication(
    tmp_path: Path,
    signing_profile: Path,
    fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "allonym.image_review_dialog.confirm_pdf_review", lambda _: True
    )
    monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
    write_atomic = pipeline._write_atomic

    def collide(
        path: Path,
        content: str | bytes,
        *,
        overwrite: bool,
    ) -> object:
        assert not overwrite
        if path.name == "route.json":
            path.write_bytes(b"concurrent")
            raise FileExistsError
        return write_atomic(path, content, overwrite=overwrite)

    monkeypatch.setattr(pipeline, "_write_atomic", collide)
    out = tmp_path / "artifacts"
    source = tmp_path / "synthetic-private-source.pdf"
    assert (
        run_cli(
            "prepare-pdf",
            str(source),
            "--out",
            str(out),
            "--signing-profile",
            str(signing_profile),
        )
        == 3
    )
    assert {path.name for path in out.iterdir()} == {"route.json"}
    assert (out / "route.json").read_bytes() == b"concurrent"


def test_pdf_refuses_literal_token_delimiters(
    tmp_path: Path,
    signing_profile: Path,
    fernet_key: bytes,
) -> None:
    out = tmp_path / "artifacts"
    result = pipeline.prepare_pipeline(
        "Synthetic reference [EMAIL_1]",
        "private-name.pdf",
        RoutingConfig(),
        fernet_key,
        out,
        signing_profile_dir=signing_profile,
        local_pdf=True,
    )
    assert result.status == ProcessingStatus.BLOCKED
    assert not out.exists()


@pytest.mark.parametrize(
    ("text", "routing"),
    [
        (
            "Public directory: reviewer@example.test",
            RoutingConfig(tokenize_types=[]),
        ),
        ("8 999\n123 45 67", RoutingConfig()),
    ],
)
def test_pdf_refuses_findings_that_cannot_be_fully_protected(
    text: str,
    routing: RoutingConfig,
    tmp_path: Path,
    signing_profile: Path,
    fernet_key: bytes,
) -> None:
    out = tmp_path / "artifacts"
    result = pipeline.prepare_pipeline(
        text,
        "private-name.pdf",
        routing,
        fernet_key,
        out,
        signing_profile_dir=signing_profile,
        local_pdf=True,
    )
    assert result.status == ProcessingStatus.BLOCKED
    assert not out.exists()
