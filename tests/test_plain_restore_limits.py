"""Plain-text restore byte limits on the CLI and the public Library API."""

from __future__ import annotations

import codecs
import hashlib
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from unittest.mock import patch

import pytest

from allonym import (
    GatewayConfig,
    IntegrityError,
    PreparedPayload,
    PrivacyGateway,
    RestoreError,
    StrictTokenError,
)
from allonym.detector import DetectorConfig, detect_entities
from allonym.models import DetectedEntity, DetectionConfidence, EntityType
from allonym.restore import _substitute
from tests.conftest import run_cli

LIMIT = 524_288
EMAIL = "synthetic.restore.boundary@example.invalid"
SENTINEL = b"Synthetic existing output"


def _pad(suffix: str, size: int, language: str) -> str:
    remaining = size - len(suffix.encode("utf-8")) - 1
    if language == "ru":
        prefix = "я" * (remaining // 2) + "." * (remaining % 2)
    else:
        prefix = "e" * remaining
    return prefix + " " + suffix


@dataclass(frozen=True)
class Case:
    gateway: PrivacyGateway
    prepared: PreparedPayload
    profile: Path
    person: str
    language: str
    version: str
    strict: bool

    @property
    def route(self) -> Path:
        return self.prepared.context._route_path

    def cli_args(self, source: str) -> list[str]:
        args = ["restore", source, "--route", str(self.route),
                "--signing-profile", str(self.profile)]
        if self.version != "2.0":
            args.append("--legacy-unsigned")
        if not self.strict:
            args.append("--lenient")
        return args

    def restore(self, response: str) -> str:
        return self.gateway.restore(
            response, context=self.prepared.context,
            legacy_unsigned=self.version != "2.0",
        ).text

    def expanding_response(self, result_bytes: int) -> tuple[str, str]:
        plain = f"{EMAIL} {EMAIL} {self.person}"
        expected = _pad(plain, result_bytes, self.language)
        # Repeated expansion and one contraction both affect the final limit.
        prefix = expected.removesuffix(plain)
        protected = prefix + "[EMAIL_1] [EMAIL_1] [PERSON_1]"
        assert len(protected.encode("utf-8")) < LIMIT
        return protected, expected


class CaseFactory(Protocol):
    def __call__(self, *, version: str = "2.0", strict: bool = True) -> Case: ...


@pytest.fixture(params=["ru", "en"])
def language(request: pytest.FixtureRequest) -> str:
    assert isinstance(request.param, str)
    return request.param


@pytest.fixture()
def make_case(
    signing_profile: Path, tmp_path: Path, fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch, language: str,
) -> CaseFactory:
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    config = tmp_path / "synthetic-entities.yaml"
    config.write_text(
        'enabled_regex_types: [EMAIL]\ndictionary: {PERSON: ["Ада", "Ada"]}\n',
        encoding="utf-8",
    )
    person = "Ада" if language == "ru" else "Ada"

    location = "Asterwick"

    def with_location(text: str, detector: DetectorConfig) -> list[DetectedEntity]:
        start = text.index(location)
        return [
            *detect_entities(text, detector),
            DetectedEntity(
                EntityType.LOC, start, start + len(location), DetectionConfidence.HIGH,
                "test", hashlib.sha256(location.encode("utf-8")).hexdigest()[:12],
            ),
        ]

    def build(*, version: str = "2.0", strict: bool = True) -> Case:
        workspace = tmp_path / "workspace"
        workspace.mkdir(exist_ok=True)
        gateway = PrivacyGateway(GatewayConfig(
            entities_config_path=config, signing_profile_dir=signing_profile,
            workspace_dir=workspace, strict=strict,
        ))
        if version == "1.2":
            with patch("allonym.pipeline.detect_entities", side_effect=with_location):
                prepared = gateway.prepare(f"{EMAIL} {person} {location}")
            assert prepared.text == "[EMAIL_1] [PERSON_1] [LOC_1]"
        else:
            prepared = gateway.prepare(f"{EMAIL} {person}")
            assert prepared.text == "[EMAIL_1] [PERSON_1]"
        case = Case(
            gateway, prepared, signing_profile, person, language, version, strict,
        )
        if version != "2.0":
            route = json.loads(case.route.read_text(encoding="utf-8"))
            route["format_version"] = version
            case.route.write_text(json.dumps(route), encoding="utf-8")
            case.route.with_name("route.json.sig").unlink()
        return case

    return build


@pytest.mark.parametrize(("version", "strict"), [
    ("2.0", True), ("2.0", False), ("1.0", True), ("1.1", False), ("1.2", True),
])
def test_api_input_limit(
    make_case: CaseFactory, version: str, strict: bool,
) -> None:
    case = make_case(version=version, strict=strict)
    exact = _pad("[PERSON_1]", LIMIT, case.language)
    expected = exact.replace("[PERSON_1]", case.person)
    assert case.restore(exact) == expected
    with_bom = "\ufeff" + _pad("[PERSON_1]", LIMIT - 3, case.language)
    assert case.restore(with_bom) == with_bom.replace("[PERSON_1]", case.person)
    with pytest.raises(RestoreError):
        case.restore(with_bom + ".")
    with pytest.raises(RestoreError) as refusal:
        case.restore(exact + ".")
    assert type(refusal.value) is RestoreError


@pytest.mark.parametrize(("version", "strict"), [("2.0", True), ("1.1", False)])
def test_api_result_limit(
    make_case: CaseFactory, version: str, strict: bool,
) -> None:
    case = make_case(version=version, strict=strict)
    exact, expected = case.expanding_response(LIMIT)
    assert case.restore(exact) == expected
    oversized, _ = case.expanding_response(LIMIT + 1)
    with (
        patch("allonym.restore._substitute", wraps=_substitute) as substitute,
        pytest.raises(RestoreError) as refusal,
    ):
        case.restore(oversized)
    substitute.assert_not_called()
    assert type(refusal.value) is RestoreError


@pytest.mark.parametrize("transport", ["file", "stdin"])
def test_cli_counts_bom_and_preserves_output(
    make_case: CaseFactory, transport: str, tmp_path: Path,
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = make_case()
    source = tmp_path / "response.txt"
    output = tmp_path / "output.txt"
    plain = _pad("[PERSON_1]", LIMIT - len(codecs.BOM_UTF8), case.language)
    exact = codecs.BOM_UTF8 + plain.encode("utf-8")
    args = case.cli_args(str(source) if transport == "file" else "-")
    args = ["--json", *args, "--out", str(output), "--overwrite"]

    def invoke(data: bytes) -> int:
        if transport == "file":
            source.write_bytes(data)
        with io.TextIOWrapper(io.BytesIO(data), encoding="utf-8") as stream:
            monkeypatch.setattr(sys, "stdin", stream)
            return run_cli(*args)

    assert invoke(exact) == 0
    expected = plain.replace("[PERSON_1]", case.person).encode("utf-8")
    assert output.read_bytes() == expected
    capsys.readouterr()
    output.write_bytes(SENTINEL)
    assert invoke(exact + b".") == 3
    captured = capsys.readouterr()
    assert not captured.err
    assert json.loads(captured.out)["error"]["code"] == "input_error"
    assert output.read_bytes() == SENTINEL
    assert not list(tmp_path.glob(".pgw_restore_*"))


@pytest.mark.parametrize("mode", ["stdout", "file", "json"])
@pytest.mark.parametrize(("version", "strict"), [("2.0", True), ("1.2", False)])
def test_cli_result_limit(
    make_case: CaseFactory, mode: str, version: str, strict: bool,
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    case = make_case(version=version, strict=strict)
    source = tmp_path / "response.txt"
    output = tmp_path / "output.txt"
    args = case.cli_args(str(source))
    if mode != "stdout":
        args += ["--out", str(output), "--overwrite"]
    if mode == "json":
        args.insert(0, "--json")

    exact, expected = case.expanding_response(LIMIT)
    source.write_bytes(exact.encode("utf-8"))
    assert run_cli(*args) == 0
    captured = capsys.readouterr()
    if mode == "stdout":
        assert captured.out == expected
    else:
        assert output.read_bytes() == expected.encode("utf-8")
        output.write_bytes(SENTINEL)

    oversized, _ = case.expanding_response(LIMIT + 1)
    source.write_bytes(oversized.encode("utf-8"))
    assert run_cli(*args) == 3
    captured = capsys.readouterr()
    if mode == "json":
        assert not captured.err
        assert json.loads(captured.out)["error"] == {
            "code": "restore_error", "type": "restore_error",
            "message": "Restoration failed.",
        }
    else:
        assert not captured.out
        assert captured.err == "Restore error: Restored text exceeds the byte limit.\n"
    if mode == "stdout":
        assert not output.exists()
    else:
        assert output.read_bytes() == SENTINEL
        output.unlink()
        assert run_cli(*args) == 3
        assert not output.exists()
    assert not list(tmp_path.glob(".pgw_restore_*"))


def test_strict_token_rejection_precedes_result_limit(
    make_case: CaseFactory, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    case = make_case()
    response, _ = case.expanding_response(LIMIT + 1)
    response += " [EMAIL_99]"
    assert len(response.encode("utf-8")) <= LIMIT
    with pytest.raises(StrictTokenError):
        case.restore(response)
    source = tmp_path / "response.txt"
    source.write_bytes(response.encode("utf-8"))
    output = tmp_path / "output.txt"
    args = ["--json", *case.cli_args(str(source)), "--out", str(output)]
    assert run_cli(*args) == 5
    captured = capsys.readouterr()
    assert json.loads(captured.out)["error"]["code"] == "strict_restore_error"
    assert not output.exists()


def test_api_artifact_integrity_precedes_size_check(make_case: CaseFactory) -> None:
    case = make_case()
    case.route.with_name("manifest.json").write_bytes(b"{}")
    with pytest.raises(IntegrityError):
        case.restore(_pad("[PERSON_1]", LIMIT + 1, case.language))


def test_api_refuses_non_utf8_string(make_case: CaseFactory) -> None:
    case = make_case()
    with pytest.raises(RestoreError) as refusal:
        case.restore("[PERSON_1] \ud800")
    assert type(refusal.value) is RestoreError
