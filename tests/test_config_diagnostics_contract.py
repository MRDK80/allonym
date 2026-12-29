"""Synthetic regression checks for existing configuration diagnostics."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from allonym import ConfigurationError, GatewayConfig, PrivacyGateway
from allonym.cli import main

_DOCUMENT = "SYNTHETIC-DOCUMENT-MARKER"
_SETTING = "SYNTHETIC-SETTING-MARKER"


def _run(*args: str) -> int:
    with patch.object(sys, "argv", ["allonym", *args]):
        with pytest.raises(SystemExit) as exc:
            main()
    assert isinstance(exc.value.code, int)
    return exc.value.code


@pytest.mark.parametrize("option", ["--routing", "--config"])
def test_json_configuration_error_is_fixed_and_does_not_log_values(
    option: str, tmp_path: Path, signing_profile: Path,
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = tmp_path / "document.txt"
    source.write_text(_DOCUMENT, encoding="utf-8")
    config = tmp_path / "synthetic-path-marker.yaml"
    config.write_text(f"{_SETTING}: value\n", encoding="utf-8")
    monkeypatch.setattr("allonym.cli.get_key", lambda: b"A" * 44)
    caplog.set_level(logging.DEBUG)

    assert _run(
        "--json", "prepare", str(source), "--signing-profile", str(signing_profile),
        "--out", str(tmp_path / "out"), option, str(config),
    ) == 3
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "schema_version": "1.0", "ok": False, "command": "prepare",
        "error": {"code": "configuration_error", "type": "configuration_error",
                  "message": "Invalid configuration."},
    }
    for value in (_DOCUMENT, _SETTING, str(config), str(tmp_path)):
        assert value not in captured.out
        assert value not in caplog.text


def test_detector_human_error_and_library_message_are_sanitized_for_unknown_field(
    tmp_path: Path, signing_profile: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture,
) -> None:
    source = tmp_path / "document.txt"
    source.write_text(_DOCUMENT, encoding="utf-8")
    config = tmp_path / "synthetic-path-marker.yaml"
    config.write_text(f"{_SETTING}: value\n", encoding="utf-8")
    from allonym.crypto import generate_key

    key = generate_key()
    monkeypatch.setattr("allonym.cli.get_key", lambda: key)
    monkeypatch.setattr("allonym.keystore.get_key", lambda: key)
    caplog.set_level(logging.DEBUG)
    assert _run(
        "prepare", str(source), "--signing-profile", str(signing_profile),
        "--out", str(tmp_path / "out"), "--config", str(config),
    ) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "Configuration error: Invalid configuration.\n"
    )

    gateway = PrivacyGateway(GatewayConfig(
        entities_config_path=config, signing_profile_dir=signing_profile,
        workspace_dir=tmp_path / "workspace",
    ))
    with pytest.raises(ConfigurationError) as error:
        gateway.prepare(_DOCUMENT)
    assert str(error.value) == "Invalid configuration."
    for value in (_DOCUMENT, _SETTING, str(config), str(tmp_path)):
        assert value not in captured.err
        assert value not in str(error.value)
        assert value not in caplog.text


@pytest.mark.parametrize("option", ["--routing", "--config"])
@pytest.mark.parametrize(
    ("config_text", "expected"),
    [
        (f"{_SETTING}: [\n", "Invalid configuration. Line 2, column 1."),
        (f"{_SETTING}: value\n", "Invalid configuration."),
    ],
)
def test_public_configuration_diagnostics(
    option: str, config_text: str, expected: str, tmp_path: Path,
    signing_profile: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture,
) -> None:
    from allonym.crypto import generate_key

    source = tmp_path / "document.txt"
    source.write_text(_DOCUMENT, encoding="utf-8")
    config = tmp_path / "synthetic-path-marker.yaml"
    config.write_text(config_text, encoding="utf-8")
    key = generate_key()
    monkeypatch.setattr("allonym.cli.get_key", lambda: key)
    monkeypatch.setattr("allonym.keystore.get_key", lambda: key)
    caplog.set_level(logging.DEBUG)
    args = ("prepare", str(source), "--signing-profile", str(signing_profile),
            "--out", str(tmp_path / "out"), option, str(config))

    assert _run(*args) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"Configuration error: {expected}\n"

    gateway_config = GatewayConfig(
        routing_config_path=config if option == "--routing" else None,
        entities_config_path=config if option == "--config" else None,
        signing_profile_dir=signing_profile,
        workspace_dir=tmp_path / "workspace",
    )
    with pytest.raises(ConfigurationError) as error:
        PrivacyGateway(gateway_config).prepare(_DOCUMENT)
    assert str(error.value) == expected

    assert _run("--json", *args) == 3
    json_output = capsys.readouterr()
    assert json_output.err == ""
    assert json.loads(json_output.out)["error"] == {
        "code": "configuration_error", "type": "configuration_error",
        "message": "Invalid configuration.",
    }
    for value in (_DOCUMENT, _SETTING, str(config), str(tmp_path), config_text):
        assert value not in captured.err
        assert value not in str(error.value)
        assert value not in json_output.out
        assert value not in caplog.text


def test_detect_missing_configuration_has_no_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = tmp_path / "document.txt"
    source.write_text(_DOCUMENT, encoding="utf-8")
    config = tmp_path / "synthetic-path-marker.yaml"
    caplog.set_level(logging.DEBUG)
    assert _run("detect", str(source), "--config", str(config)) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Configuration error: Invalid configuration.\n"
    for value in (_DOCUMENT, str(config), str(tmp_path)):
        assert value not in captured.err
        assert value not in caplog.text
