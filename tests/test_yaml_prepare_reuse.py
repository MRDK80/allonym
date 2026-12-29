"""One checked YAML input per prepare call, with independent output checks."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

from allonym import (
    DetectionError,
    GatewayConfig,
    KeyStoreError,
    PrivacyGateway,
    cli,
    keystore,
    structured_document,
)
from allonym.json_document import JsonValue
from allonym.models import InputError
from allonym.pipeline import prepare_pipeline
from allonym.routing import load_routing_config
from allonym.yaml_document import parse_yaml_document
from tests.conftest import run_cli

_SOURCE = 'mail: "one@example.test"\nvalues: [null, true, false, "001", 1.2300e+50]'


@pytest.fixture()
def gateway(tmp_path: Path, signing_profile: Path) -> PrivacyGateway:
    return PrivacyGateway(GatewayConfig(
        workspace_dir=tmp_path / "workspace", signing_profile_dir=signing_profile,
    ))


@pytest.fixture()
def calls(monkeypatch: pytest.MonkeyPatch, fernet_key: bytes) -> list[str]:
    events: list[str] = []

    def parse(text: str) -> JsonValue:
        events.append(text)
        return parse_yaml_document(text)

    def get_key() -> bytes:
        events.append("key")
        return fernet_key

    monkeypatch.setattr(structured_document, "parse_yaml_document", parse)
    monkeypatch.setattr(cli, "get_key", get_key)
    monkeypatch.setattr(keystore, "get_key", get_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    return events


def _cli(root: Path, profile: Path, text: str) -> int:
    path = root / "input.yaml"
    path.write_bytes(text.encode())
    return run_cli(
        "prepare", str(path), "--input-format", "yaml",
        "--signing-profile", str(profile), "--out", str(root / "out"),
    )


@pytest.mark.parametrize("source", [_SOURCE, "null"])
def test_source_then_key_then_exact_output(
    source: str, gateway: PrivacyGateway, tmp_path: Path,
    signing_profile: Path, calls: list[str],
) -> None:
    assert _cli(tmp_path, signing_profile, source) == 0
    protected = (tmp_path / "out" / "prompt.txt").read_bytes().decode()
    assert calls == [source, "key", protected]
    calls.clear()
    payload = gateway.prepare(source, input_format="yaml")
    try:
        assert payload.text == protected
        assert calls == [source, "key", payload.text]
        restored = gateway.restore(protected, context=payload.context)
        assert parse_yaml_document(restored.text) == parse_yaml_document(source)
    finally:
        gateway.discard(payload.context)


def test_pipeline_string_still_validates_source(
    tmp_path: Path, signing_profile: Path, fernet_key: bytes, calls: list[str],
) -> None:
    target = tmp_path / "out"
    with pytest.raises(InputError):
        prepare_pipeline(
            "bad: [", "test", load_routing_config(None), fernet_key, target,
            document_format="yaml", signing_profile_dir=signing_profile,
        )
    assert calls == ["bad: ["]
    assert not target.exists()


def test_delayed_key_does_not_mix_overlapping_calls(
    gateway: PrivacyGateway, monkeypatch: pytest.MonkeyPatch,
    fernet_key: bytes, calls: list[str],
) -> None:
    waiting, resume = Event(), Event()

    def wait_for_both() -> bytes:
        if not waiting.is_set():
            waiting.set()
            assert resume.wait(timeout=10)
        return fernet_key

    def round_trip(text: str) -> str:
        payload = gateway.prepare(text, input_format="yaml")
        try:
            return gateway.restore(payload.text, context=payload.context).text
        finally:
            gateway.discard(payload.context)

    monkeypatch.setattr(keystore, "get_key", wait_for_both)
    sources = [_SOURCE, 'почта: "two@example.test"\nномер: 9007199254740993.25']
    # Complete the second call while the first is waiting for its key.
    # This overlaps the source lifetimes without contending for the profile lock.
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(round_trip, sources[0])
        try:
            assert waiting.wait(timeout=10)
            second = round_trip(sources[1])
        finally:
            resume.set()
        results = [first.result(), second]
    for source, result in zip(sources, results, strict=True):
        assert parse_yaml_document(result) == parse_yaml_document(source)
        assert calls.count(source) == 1


@pytest.mark.parametrize("cancel", [True, False])
def test_interrupted_key_does_not_publish_or_retain_workspace(
    cancel: bool, gateway: PrivacyGateway, tmp_path: Path, signing_profile: Path,
    monkeypatch: pytest.MonkeyPatch, calls: list[str],
) -> None:
    from allonym.json_document import DocumentError
    from allonym.structured_document import CheckedYamlSource

    pending: list[CheckedYamlSource] = []

    class TrackedSource(CheckedYamlSource):
        def __init__(self, source: str) -> None:
            super().__init__(source)
            pending.append(self)

    def interrupt() -> bytes:
        if cancel:
            raise KeyboardInterrupt
        raise keystore.KeystoreError("unavailable")

    with monkeypatch.context() as keys:
        keys.setattr(structured_document, "CheckedYamlSource", TrackedSource)
        keys.setattr(keystore, "get_key", interrupt)
        keys.setattr(cli, "get_key", interrupt)
        if cancel:
            with pytest.raises(KeyboardInterrupt):
                _cli(tmp_path, signing_profile, _SOURCE)
        else:
            assert _cli(tmp_path, signing_profile, _SOURCE) == 4
        with pytest.raises(KeyboardInterrupt if cancel else KeyStoreError):
            gateway.prepare(_SOURCE, input_format="yaml")
    assert len(pending) == 2
    for checked in pending:
        with pytest.raises(DocumentError):
            checked.take(_SOURCE, "yaml")
    assert calls == [_SOURCE, _SOURCE]
    assert not (tmp_path / "out").exists()
    assert not list((tmp_path / "workspace").glob("*"))
    payload = gateway.prepare("null", input_format="yaml")
    gateway.discard(payload.context)
    assert payload.text == "null"


@pytest.mark.parametrize("case", ["syntax", "depth", "nodes", "bytes", "canonical"])
def test_refuse_before_key_on_both_surfaces(
    case: str, tmp_path: Path, signing_profile: Path, gateway: PrivacyGateway,
    monkeypatch: pytest.MonkeyPatch, calls: list[str],
) -> None:
    from allonym import json_document, yaml_document

    if case == "nodes":
        monkeypatch.setattr(yaml_document, "_MAX_NODES", 10)
    if case == "canonical":
        monkeypatch.setattr(json_document, "MAX_JSON_BYTES", 128)
    source = {
        "syntax": "a: [",
        "depth": "[" * 65 + "null" + "]" * 65,
        "nodes": "[0,1,2,3,4,5,6,7,8,9]",
        "bytes": "x" * 524289,
        "canonical": '"' + r"\N" * 24 + '"',
    }[case]
    assert _cli(tmp_path, signing_profile, source) == 3
    with pytest.raises(DetectionError, match="Invalid YAML input"):
        gateway.prepare(source, input_format="yaml")
    assert "key" not in calls
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "workspace").exists()


def test_checked_source_is_bound_to_one_input_and_one_use() -> None:
    from allonym.json_document import DocumentError
    from allonym.structured_document import CheckedYamlSource

    checked = CheckedYamlSource(_SOURCE)
    assert _SOURCE not in repr(checked)
    assert checked.take(_SOURCE, "yaml") == parse_yaml_document(_SOURCE)
    with pytest.raises(DocumentError):
        checked.take(_SOURCE, "yaml")
    with pytest.raises(DocumentError):
        CheckedYamlSource(_SOURCE).take(_SOURCE, "json")
    with pytest.raises(DocumentError):
        CheckedYamlSource(_SOURCE).take("null", "yaml")
    revoked = CheckedYamlSource("null")
    revoked.discard()
    with pytest.raises(DocumentError):
        revoked.take("null", "yaml")


def test_independent_output_verification_refuses_changed_value(
    gateway: PrivacyGateway, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    signing_profile: Path, calls: list[str],
) -> None:
    monkeypatch.setattr(
        "allonym.json_prepare.serialize_structured", lambda *_: '{"field":false}',
    )
    source = "field: true"
    assert _cli(tmp_path, signing_profile, source) != 0
    with pytest.raises(DetectionError):
        gateway.prepare(source, input_format="yaml")
    assert calls == [source, "key", '{"field":false}'] * 2
    assert not (tmp_path / "out").exists()
    assert not list((tmp_path / "workspace").glob("*"))
