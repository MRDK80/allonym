"""Public local-only DOCX workflow and fail-closed regression coverage."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from allonym import (
    ConfigurationError,
    DetectionError,
    GatewayConfig,
    PrivacyGateway,
    StrictTokenError,
)
from allonym.docx_package import write_docx_parts
from allonym.docx_xml import write_docx_xml
from allonym.json_prepare import ProtectedContent
from allonym.models import DetectedEntity, DetectionConfidence, EntityType, TokenRecord
from tests.conftest import run_cli

_TEXT = "RU: текст, A & B.\n\nEN: contact case@example.test"
_PROTECTED = _TEXT.replace("case@example.test", "[EMAIL_1]")


def _make_docx(path: Path, text: str, *, split: bool = False) -> Path:
    parts = write_docx_xml(text.split("\n"))
    if split:
        name = "word/document.xml"
        parts[name] = parts[name].replace(
            b"case@example.test", b"case@</w:t></w:r><w:r><w:t>example.test"
        )
    path.write_bytes(write_docx_parts(parts))
    return path


@pytest.fixture(autouse=True)
def synthetic_keys(monkeypatch: pytest.MonkeyPatch, fernet_key: bytes) -> None:
    monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])


@pytest.fixture()
def gateway(tmp_path: Path, signing_profile: Path) -> PrivacyGateway:
    return PrivacyGateway(GatewayConfig(
        signing_profile_dir=signing_profile, workspace_dir=tmp_path / "workspace",
        strict=False,
    ))


def test_library_docx_creates_local_file_and_protected_text(
    gateway: PrivacyGateway, tmp_path: Path,
) -> None:
    from allonym.docx_document import read_docx_text

    source = _make_docx(tmp_path / "source.docx", _TEXT, split=True)
    protected = tmp_path / "local-protected.docx"
    prepared = gateway.prepare_docx(source, output_path=protected)
    try:
        assert prepared.text == _PROTECTED
        assert read_docx_text(protected) == _PROTECTED
        assert read_docx_text(source) == _TEXT
        responses: tuple[Path | str, ...] = (protected, prepared.text)
        for index, response in enumerate(responses):
            restored_path = tmp_path / f"local-result-{index}.docx"
            restored = gateway.restore_docx(
                response, context=prepared.context, output_path=restored_path,
            )
            assert restored.text == read_docx_text(restored_path) == _TEXT
            assert restored.tokens_restored == 1
    finally:
        gateway.discard(prepared.context)


def test_docx_edits_are_refused_before_manifest_access(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepared = gateway.prepare_docx(
        _make_docx(tmp_path / "source.docx", _TEXT),
        output_path=tmp_path / "protected.docx",
    )
    try:
        def unexpected_manifest(*_args: object) -> bytes:
            pytest.fail("Changed DOCX must be rejected before opening the manifest")

        monkeypatch.setattr("allonym.restore.read_signed_manifest", unexpected_manifest)
        edited = _make_docx(
            tmp_path / "edited.docx", _PROTECTED.replace("contact", "note")
        )
        denied = tmp_path / "denied.docx"
        with pytest.raises(StrictTokenError):
            gateway.restore_docx(edited, context=prepared.context, output_path=denied)
        assert not denied.exists()
    finally:
        gateway.discard(prepared.context)


def test_invalid_docx_is_refused_before_keyring(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "synthetic-private-name.docx"
    source.write_bytes(b"not a DOCX")

    def unexpected_key() -> bytes:
        pytest.fail("Refused DOCX reached the keyring")

    monkeypatch.setattr("allonym.keystore.get_key", unexpected_key)
    output = tmp_path / "protected.docx"
    with pytest.raises(DetectionError) as error:
        gateway.prepare_docx(source, output_path=output)
    assert source.name not in str(error.value)
    assert not output.exists()


def test_docx_cross_paragraph_replacement_never_exports(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "sample\nword"
    source = _make_docx(tmp_path / "source.docx", text)
    record = TokenRecord(
        "[DOCUMENT_1]", EntityType.DOCUMENT, "test", source_span=(0, 11)
    )
    monkeypatch.setattr(
        "allonym.pipeline._protect_text",
        lambda *_args, **_kwargs: ProtectedContent("[DOCUMENT_1]", [record], [text], 1),
    )
    output = tmp_path / "protected.docx"
    with pytest.raises(DetectionError):
        gateway.prepare_docx(source, output_path=output)
    assert not output.exists()


def test_docx_prepare_preserves_existing_destination(
    gateway: PrivacyGateway, tmp_path: Path,
) -> None:
    source = _make_docx(tmp_path / "source.docx", _TEXT)
    existing = tmp_path / "existing.docx"
    existing.write_bytes(b"existing")
    with pytest.raises(ConfigurationError):
        gateway.prepare_docx(source, output_path=existing)
    assert existing.read_bytes() == b"existing"


def test_cli_docx_route_is_bound_and_restore_is_local(
    signing_profile: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    from allonym.docx_document import read_docx_text

    source = _make_docx(tmp_path / "source.docx", _TEXT, split=True)
    workspace = tmp_path / "prepared"
    auth = ("--signing-profile", str(signing_profile))
    assert run_cli("prepare-docx", str(source), "--out", str(workspace), *auth) == 0
    assert _PROTECTED not in capsys.readouterr().out
    route_path = workspace / "route.json"
    route = json.loads(route_path.read_bytes())
    prompt = workspace / "prompt.txt"
    assert route["format_version"] == "2.5"
    assert route["document_format"] == "docx"
    assert route["docx_text_sha256"] == hashlib.sha256(prompt.read_bytes()).hexdigest()
    assert prompt.read_bytes().decode("utf-8") == _PROTECTED
    assert read_docx_text(workspace / "protected.docx") == _PROTECTED

    output = tmp_path / "restored.docx"
    assert run_cli(
        "restore-docx", str(prompt), "--response-format", "text",
        "--route", str(route_path), "--out", str(output), *auth,
    ) == 0
    assert _TEXT not in capsys.readouterr().out
    assert read_docx_text(output) == _TEXT

    leaked = tmp_path / "refused.txt"
    assert run_cli(
        "restore", str(prompt), "--route", str(route_path), "--out", str(leaked), *auth,
    ) != 0
    assert not leaked.exists()


def test_cli_docx_route_collision_rolls_back_own_output(
    signing_profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym import pipeline

    source = _make_docx(tmp_path / "source.docx", _TEXT)
    out = tmp_path / "prepared"
    write_atomic = pipeline._write_atomic

    def collide(
        path: Path, content: str | bytes, *, overwrite: bool,
    ) -> object:
        if path.name == "route.json":
            path.write_bytes(b"concurrent file")
            raise FileExistsError
        return write_atomic(path, content, overwrite=overwrite)

    monkeypatch.setattr(pipeline, "_write_atomic", collide)
    assert run_cli(
        "prepare-docx", str(source), "--out", str(out),
        "--signing-profile", str(signing_profile),
    ) == 3
    assert {path.name for path in out.iterdir()} == {"route.json"}
    assert (out / "route.json").read_bytes() == b"concurrent file"


def test_cli_docx_refuses_a_detection_excluded_by_routing(
    signing_profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "Example AB"
    source = _make_docx(tmp_path / "source.docx", text)
    finding = DetectedEntity(
        EntityType.PERSON, 0, len(text), DetectionConfidence.HIGH, "dictionary", "test",
    )
    monkeypatch.setattr(
        "allonym.pipeline.detect_entities", lambda *_args, **_kwargs: [finding]
    )
    routing = tmp_path / "routing.yaml"
    routing.write_text("rules:\n  tokenize_types: [EMAIL]\n", encoding="utf-8")
    out = tmp_path / "prepared"
    assert run_cli(
        "prepare-docx", str(source), "--out", str(out), "--routing", str(routing),
        "--signing-profile", str(signing_profile),
    ) == 3
    assert not out.exists()
