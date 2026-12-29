"""Compatibility and validation of detector and routing profiles (ADR-660)."""

from collections.abc import Callable
from pathlib import Path

import pytest

from allonym.detector import DetectorConfig, load_config
from allonym.models import ConfigurationError
from allonym.routing import RoutingConfig, load_routing_config


@pytest.mark.parametrize("load", [load_config, load_routing_config])
@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"# Defaults\n",
        b"null\n",
        b"[]\n",
        b"{}\n---\n{}\n",
        b"{}\xff\n",
        b"\"unknown\": {}\nunknown: {}\n",
        b"<<: {}\n",
        b"unknown: &node [*node]\n",
    ],
)
def test_invalid_yaml_profile(
    tmp_path: Path, load: Callable[[Path], object], content: bytes,
) -> None:
    path = tmp_path / "profile.yaml"
    path.write_bytes(content)
    with pytest.raises(ConfigurationError):
        load(path)


@pytest.mark.parametrize(
    "load,content",
    [
        (load_config, "financial_identifiers: true\nfinancial_identifiers: false\n"),
        (load_config, "dictionary: {ORG: [One], ORG: [Two]}"),
        (load_config, "dictionary: {ORG: [One], org: [Two]}"),
        (load_config, "local_ner: {model_dir: first, model_dir: second}"),
        (load_config, "enabled_regex_types: [EMAIL, 4]"),
        (load_config, "enabled_regex_types: [PERSON]"),
        (load_config, "enabled_regex_types: EMAIL"),
        (load_config, "dictionary: {PERSON: [1]}"),
        (load_config, "dictionary: {ORG: One}"),
        (load_config, "dictionary: {DOCUMENT: [One]}"),
        (load_config, "dictionary: {ORG: [' ']}"),
        (load_config, "dictionary: null"),
        (load_config, "local_ner: {model_dir: models, enabled: true}"),
        (load_config, "financial_identifiers: 1"),
        (load_config, "unknown: true"),
        (load_routing_config, "overwrite: false\noverwrite: true\n"),
        (load_routing_config, "rules: {tokenize: [EMAIL], tokenize: [HOST]}"),
        (load_routing_config, "rules: {<<: {tokenize: [EMAIL]}}"),
        (load_routing_config, "rules: null"),
        (load_routing_config, "rules: {tokenize: null}"),
        (load_routing_config, "output_dir: ' '"),
    ],
)
def test_invalid_profile_fields(
    tmp_path: Path, load: Callable[[Path], object], content: str,
) -> None:
    path = tmp_path / "profile.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigurationError):
        load(path)


def test_explicit_empty_mapping_uses_defaults(tmp_path: Path) -> None:
    path = tmp_path / "profile.yaml"
    path.write_text("{}\n", encoding="utf-8")

    assert load_config(path) == DetectorConfig()
    assert load_routing_config(path) == RoutingConfig()


def test_compatible_detector_profile(tmp_path: Path) -> None:
    path = tmp_path / "entities.yaml"
    path.write_bytes((
        "dictionary:\r\n"
        "  org: &names [Организация, '001']\r\n"
        "  project: *names\r\n"
        "enabled_regex_types: [email, HOST, EMAIL]\r\n"
        "local_ner: {model_dir: models}\r\n"
        "financial_identifiers: true\r\n"
    ).encode("utf-8-sig"))

    assert load_config(path) == DetectorConfig(
        dictionary={"org": ["Организация", "001"], "project": ["Организация", "001"]},
        enabled_regex_types={"EMAIL", "HOST"},
        ner_model_dir=tmp_path / "models",
        financial_identifiers=True,
    )


def test_compatible_routing_profile(tmp_path: Path) -> None:
    path = tmp_path / "routing.yaml"
    path.write_bytes((
        "output_dir: &output './защищённое'\r\n"
        "overwrite: false\r\n"
        "rules: {tokenize: &empty [], block_unconditionally: *empty}\r\n"
    ).encode("utf-8-sig"))

    assert load_routing_config(path) == RoutingConfig(
        output_dir="./защищённое", tokenize_types=[], block_unconditionally=[],
    )
