"""Synthetic, currently expected gaps found by the issue 516 audit."""

from pathlib import Path

import pytest

from allonym.detector import DetectorConfig, detect_entities
from allonym.models import EntityType, ProcessingStatus
from allonym.pipeline import PipelineResult, _protect_text, prepare_pipeline
from allonym.routing import RoutingConfig
from allonym.structured_document import DocumentFormat
from allonym.validator import validate


@pytest.mark.parametrize("language", ("RU", "EN"))
@pytest.mark.parametrize(
    ("kind", "value"),
    (
        ("DICTIONARY_OOV", "Вымышленная Смирнова"),
        ("METRIC", "12,5 %"),
        ("DOCUMENT", "ДГ-А-14"),
        ("DURATION", "17 дней"),
    ),
)
def test_positive_value_cannot_leave_in_protected_text(
    language: str, kind: str, value: str
) -> None:
    prefix = "Секретный" if language == "RU" else "Private"
    label = {
        "DOCUMENT": "internal contract",
        "DICTIONARY_OOV": "internal person",
        "METRIC": "internal conversion",
        "DURATION": "internal response time",
    }.get(kind, kind)
    text = f"{prefix} {label}: {value}."
    config = DetectorConfig(
        dictionary={
            "ORG": ["ООО Северный Маяк"],
            "PERSON": ["Синтетический Иванов"],
        },
        financial_identifiers=True,
    )
    result = _protect_text(text, config, RoutingConfig())
    assert (
        isinstance(result, PipelineResult) and result.status != ProcessingStatus.OK
    ) or (not isinstance(result, PipelineResult) and value not in result.text)


@pytest.mark.parametrize("language", ("RU", "EN"))
@pytest.mark.parametrize(
    ("kind", "value", "expected_rule"),
    (
        ("IPV6", "2001:db8::1", "ipv6"),
        ("BEARER", "Bearer synthetic-access-123", "high_entropy"),
    ),
)
def test_independent_validation_blocks_detector_gap(
    language: str, kind: str, value: str, expected_rule: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prefix = "Секретный" if language == "RU" else "Private"
    text = f"{prefix} {kind}: {value}."
    result = validate(text, financial_identifiers=True)
    assert result.status == ProcessingStatus.BLOCKED
    assert any(item.rule == expected_rule for item in result.findings)

    monkeypatch.setattr("allonym.detector._collect_ipv6_and_bearer", lambda _: [])
    prepared = _protect_text(
        text, DetectorConfig(financial_identifiers=True), RoutingConfig(),
    )
    assert isinstance(prepared, PipelineResult)
    assert prepared.status == ProcessingStatus.BLOCKED
    assert expected_rule in prepared.message
    assert prepared.prompt_path is None


@pytest.mark.parametrize("language", ("RU", "EN"))
@pytest.mark.parametrize(
    ("kind", "value", "secret_kind"),
    (
        ("IPV6", "2001:db8::1", None),
        ("BEARER", "Bearer synthetic-access-123", "API_TOKEN"),
    ),
)
def test_detector_reports_value_caught_by_independent_validator(
    language: str, kind: str, value: str, secret_kind: str | None,
) -> None:
    prefix = "Секретный" if language == "RU" else "Private"
    text = f"{prefix} {kind}: {value}."
    findings = detect_entities(text, DetectorConfig(financial_identifiers=True))
    start = text.index(value)
    end = start + len(value)
    assert [
        (item.start, item.end, item.entity_type, item.secret_kind)
        for item in findings
    ] == [(start, end, EntityType.HOST, secret_kind)]


@pytest.mark.parametrize(
    ("text", "span"),
    (
        ("Локальный узел: (::1).", "::1"),
        ("Private internal host: https://[2001:db8::1]:8443/status", "2001:db8::1"),
        ("Private internal host: (::ffff:192.0.2.1).", "::ffff:192.0.2.1"),
        ("Private internal host: [2001:db8:0:1:0:0:0:1]:8443", "2001:db8:0:1:0:0:0:1"),
        ("Authorization: bearer abc", "bearer abc"),
        ("Authorization: Bearer abc=.", "Bearer abc="),
    ),
)
def test_network_finding_has_exact_offsets_and_blocks(text: str, span: str) -> None:
    config = DetectorConfig(enabled_regex_types={"ENDPOINT"})
    findings = detect_entities(text, config)
    assert any(text[item.start:item.end] == span for item in findings)
    result = _protect_text(text, config, RoutingConfig())
    assert isinstance(result, PipelineResult)
    assert result.status == ProcessingStatus.BLOCKED
    assert span not in repr(result)


@pytest.mark.parametrize(
    "text",
    (
        "Version 10:20", "Operator ::", "ref: 2001:db8::1z",
        "ref: 2001:db8::1/64", "ref: [2001:db8::1.]",
    ),
)
def test_network_detector_does_not_find_partial_addresses(text: str) -> None:
    assert not detect_entities(text, DetectorConfig())


@pytest.mark.parametrize("language", ("RU", "EN"))
@pytest.mark.parametrize(
    ("example", "blocked"),
    (("2001-db8-example.", True), ("2001-db8", False),
     ("Bearer example.", False)),
)
def test_public_network_example_is_unchanged(
    language: str, example: str, blocked: bool,
) -> None:
    prefix = "Публичный пример" if language == "RU" else "Public notation"
    text = f"{prefix}: {example}"
    assert detect_entities(text, DetectorConfig()) == []
    result = _protect_text(text, DetectorConfig(), RoutingConfig())
    if blocked:
        # The frozen input with punctuation already triggers independent entropy.
        assert isinstance(result, PipelineResult)
        assert result.status == ProcessingStatus.BLOCKED
        assert "high_entropy" in result.message
    else:
        assert not isinstance(result, PipelineResult)
        assert result.text == text


@pytest.mark.parametrize(
    ("document_format", "text"),
    (
        ("text", "Private internal document: 2001:db8::1."),
        ("json", '{"private_doc": "https://[2001:db8::1]:8443/status"}'),
        ("yaml", 'private_doc: "Authorization: Bearer abc"'),
    ),
)
def test_network_block_creates_no_export(
    document_format: DocumentFormat,
    text: str,
    signing_profile: Path,
    tmp_path: Path,
    fernet_key: bytes,
) -> None:
    out_dir = tmp_path / "out"
    result = prepare_pipeline(
        text=text,
        source_ref="synthetic",
        routing_cfg=RoutingConfig(),
        key=fernet_key,
        out_dir=out_dir,
        signing_profile_dir=signing_profile,
        document_format=document_format,
    )
    assert result.status == ProcessingStatus.BLOCKED
    assert not out_dir.exists()


@pytest.mark.parametrize("language", ("RU", "EN"))
@pytest.mark.parametrize(
    "value", ("hxxps://example.test/public", "HXXPS://EXAMPLE.TEST/public"),
)
def test_public_endpoint_notation_remains_unchanged(language: str, value: str) -> None:
    prefix = "Публичный" if language == "RU" else "Public"
    text = f"{prefix} notation: {value}."
    assert detect_entities(text, DetectorConfig()) == []
    result = _protect_text(text, DetectorConfig(), RoutingConfig())
    assert not isinstance(result, PipelineResult)
    assert result.text == text


@pytest.mark.parametrize(
    ("value", "expected_type"),
    (
        ("https://example.test/public", EntityType.ENDPOINT),
        ("hxxps://internal.test/public", EntityType.RESOURCE),
        ("hxxps://example.test/private", EntityType.RESOURCE),
        ("hxxps://example.test/public/files", EntityType.RESOURCE),
        ("hxxps://example.test/public?a=demo", EntityType.RESOURCE),
        ("hxxps://example.test/public#note", EntityType.RESOURCE),
        ("(hxxps://example.test/public).", EntityType.RESOURCE),
        ("«hxxps://example.test/public».", EntityType.RESOURCE),
        ("/example.test/public", EntityType.RESOURCE),
        ("/var/synthetic/private", EntityType.RESOURCE),
    ),
)
def test_endpoint_and_path_detection_is_preserved(
    value: str, expected_type: EntityType,
) -> None:
    assert any(
        item.entity_type == expected_type
        for item in detect_entities(value, DetectorConfig())
    )
    result = _protect_text(value, DetectorConfig(), RoutingConfig())
    if isinstance(result, PipelineResult):
        assert result.status == ProcessingStatus.BLOCKED
        assert result.prompt_path is None
    else:
        assert value not in result.text


def test_public_notation_preserves_neighboring_protections(
    signing_profile: Path, tmp_path: Path, fernet_key: bytes,
) -> None:
    public = "hxxps://example.test/public"
    path = "/var/synthetic/private"
    text = f"Public notation: {public}.\nPrivate resource: {path}."
    result = _protect_text(text, DetectorConfig(), RoutingConfig())
    assert not isinstance(result, PipelineResult)
    assert public in result.text
    assert path not in result.text
    assert len(result.records) == 1
    assert result.records[0].entity_type == EntityType.RESOURCE

    secret = "Authorization: Bearer abc"  # pragma: allowlist secret
    out_dir = tmp_path / "out"
    blocked = prepare_pipeline(
        text=f"{text}\n{secret}", source_ref="synthetic", routing_cfg=RoutingConfig(),
        key=fernet_key, out_dir=out_dir, signing_profile_dir=signing_profile,
    )
    assert blocked.status == ProcessingStatus.BLOCKED
    assert blocked.prompt_path is None
    assert not out_dir.exists()
    assert secret not in repr(blocked)
