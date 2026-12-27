"""Verify the XLSX commands and facade with synthetic local workbooks."""

import json
from pathlib import Path

import pytest

from allonym import ConfigurationError, GatewayConfig, PrivacyGateway, StrictTokenError
from allonym.xlsx_document import read_xlsx_projection, verified_xlsx_bytes
from tests.conftest import run_cli

_CELLS = [["A1", "RU текст"], ["C1", ""], ["A3", "00123"], ["B3", "case@example.test"]]
_NETWORK_PATH = "//example.test/share/synthetic-private-path"
_DEVICE_PATH = r"\\.\synthetic-private-device"


def _source(path: Path) -> Path:
    path.write_bytes(verified_xlsx_bytes(json.dumps(_CELLS)))
    return path


@pytest.fixture(autouse=True)
def synthetic_keys(monkeypatch: pytest.MonkeyPatch, fernet_key: bytes) -> None:
    monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])


def test_library_xlsx_restores_exact_cells_and_refuses_edits(
    tmp_path: Path, signing_profile: Path,
) -> None:
    source = _source(tmp_path / "source.xlsx")
    protected = tmp_path / "review.xlsx"
    gateway = PrivacyGateway(GatewayConfig(
        signing_profile_dir=signing_profile,
        workspace_dir=tmp_path / "work",
        strict=False,
    ))
    prepared = gateway.prepare_xlsx(source, output_path=protected)
    try:
        expected = [*_CELLS[:-1], ["B3", "[EMAIL_1]"]]
        assert json.loads(prepared.text) == expected
        assert json.loads(read_xlsx_projection(protected)) == expected

        responses: tuple[Path | str, ...] = (protected, prepared.text)
        for index, response in enumerate(responses):
            output = tmp_path / f"result-{index}.xlsx"
            restored = gateway.restore_xlsx(
                response, context=prepared.context, output_path=output,
            )
            assert json.loads(restored.text) == _CELLS
            assert json.loads(read_xlsx_projection(output)) == _CELLS

        refused = tmp_path / "refused.xlsx"
        edited = prepared.text.replace('"B3"', '"C3"')
        with pytest.raises(StrictTokenError):
            gateway.restore_xlsx(edited, context=prepared.context, output_path=refused)
        assert not refused.exists()
    finally:
        gateway.discard(prepared.context)


def test_xlsx_prepare_refuses_to_replace_library_destination(
    tmp_path: Path, signing_profile: Path,
) -> None:
    source = _source(tmp_path / "source.xlsx")
    destination = tmp_path / "existing.xlsx"
    destination.write_bytes(b"existing")
    workspace = tmp_path / "work"
    gateway = PrivacyGateway(GatewayConfig(
        signing_profile_dir=signing_profile,
        workspace_dir=workspace,
        keep_artifacts=True,
    ))

    with pytest.raises(ConfigurationError):
        gateway.prepare_xlsx(source, output_path=destination)

    assert destination.read_bytes() == b"existing"
    assert not list(workspace.glob("*/route.json"))


def test_cli_xlsx_uses_protected_json_and_refuses_generic_restore(
    tmp_path: Path, signing_profile: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    source = _source(tmp_path / "synthetic-source-name.xlsx")
    workspace = tmp_path / "prepared"
    auth = ("--signing-profile", str(signing_profile))
    assert run_cli("prepare-xlsx", str(source), "--out", str(workspace), *auth) == 0
    prepared_cli = capsys.readouterr()
    assert source.name not in prepared_cli.out
    assert "[EMAIL_1]" not in prepared_cli.out
    assert prepared_cli.err == ""

    prompt = workspace / "prompt.txt"
    route_path = workspace / "route.json"
    route = json.loads(route_path.read_bytes())
    assert route["document_format"] == "xlsx"
    assert route["source_ref"] == "local:xlsx"
    protected = workspace / "protected.xlsx"
    projection = prompt.read_bytes()
    assert json.loads(read_xlsx_projection(protected)) == json.loads(projection)
    assert b"case@example.test" not in projection

    output = tmp_path / "restored.xlsx"
    restore_args = (
        "restore-xlsx", str(prompt), "--response-format", "json",
        "--route", str(route_path), "--out", str(output), *auth,
    )
    assert run_cli(*restore_args) == 0
    restored_cli = capsys.readouterr()
    assert "case@example.test" not in restored_cli.out
    assert "case@example.test" not in restored_cli.err
    assert json.loads(read_xlsx_projection(output)) == _CELLS
    original_bytes = output.read_bytes()
    assert run_cli(*restore_args) == 3
    assert output.read_bytes() == original_bytes

    refused = tmp_path / "refused.txt"
    assert run_cli(
        "restore", str(prompt), "--route", str(route_path),
        "--out", str(refused), *auth,
    ) != 0
    assert not refused.exists()


@pytest.mark.parametrize(
    "option", ["--out", "--routing", "--config", "--signing-profile"],
)
def test_cli_xlsx_prepare_refuses_nonlocal_path_before_reading_input(
    option: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_workbook(_source: Path) -> str:
        pytest.fail("A nonlocal configuration should be rejected before workbook I/O")

    monkeypatch.setattr("allonym.cli.read_xlsx_projection", unexpected_workbook)
    assert run_cli("prepare-xlsx", "source.xlsx", option, _NETWORK_PATH) == 3
    assert _NETWORK_PATH not in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--route", "--signing-profile"])
def test_cli_xlsx_restore_refuses_device_path_before_reading_input(
    option: str, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_workbook(_source: Path) -> str:
        pytest.fail("A device path should be rejected before workbook I/O")

    monkeypatch.setattr("allonym.cli.read_xlsx_projection", unexpected_workbook)
    output = tmp_path / "restored.xlsx"
    args = {"--route": "route.json", option: _DEVICE_PATH}
    flags = [value for pair in args.items() for value in pair]
    assert run_cli("restore-xlsx", "source.xlsx", "--out", str(output), *flags) == 3
    assert _DEVICE_PATH not in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize(
    "config",
    [
        GatewayConfig(routing_config_path=Path(_NETWORK_PATH)),
        GatewayConfig(entities_config_path=Path(_NETWORK_PATH)),
        GatewayConfig(workspace_dir=Path(_NETWORK_PATH)),
        GatewayConfig(signing_profile_dir=Path(_NETWORK_PATH)),
    ],
    ids=("routing", "entities", "workspace", "signing-profile"),
)
def test_xlsx_library_refuses_nonlocal_configuration_before_reading_input(
    config: GatewayConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_workbook(_source: Path) -> str:
        pytest.fail("A nonlocal configuration should be rejected before workbook I/O")

    monkeypatch.setattr("allonym.facade.read_xlsx_projection", unexpected_workbook)
    output = tmp_path / "protected.xlsx"
    with pytest.raises(ConfigurationError, match="requires local paths"):
        PrivacyGateway(config).prepare_xlsx(Path("source.xlsx"), output_path=output)
    assert not output.exists()
