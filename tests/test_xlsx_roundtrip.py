"""Strict XLSX protection and restoration through the signed pipeline."""

import json
from pathlib import Path

import pytest

from allonym.models import InputError, ProcessingStatus, RestoreStrictError
from allonym.pipeline import prepare_pipeline
from allonym.restore import restore_text
from allonym.routing import RoutingConfig
from allonym.xlsx_document import (
    parse_xlsx_projection,
    read_xlsx_projection,
    serialize_xlsx_projection,
    xlsx_projection_sha256,
)
from allonym.xlsx_package import read_xlsx_parts

CELLS = [
    ("A1", "RU текст"),
    ("C1", "00123"),
    ("A2", ""),
    ("B2", " EN contact case@example.test "),
]
PROTECTED = [*CELLS[:-1], ("B2", " EN contact [EMAIL_1] ")]


def _prepare(
    tmp_path: Path, signing_profile: Path, key: bytes, cells: list[tuple[str, str]],
) -> Path:
    out_dir = tmp_path / "prepared"
    result = prepare_pipeline(
        serialize_xlsx_projection(cells), "content-free", RoutingConfig(), key, out_dir,
        signing_profile_dir=signing_profile, local_xlsx=True,
    )
    assert result.status == ProcessingStatus.OK
    assert (out_dir / "route.json").is_file()
    return out_dir


def test_xlsx_roundtrip_preserves_coordinate_string_and_explicit_empty(
    signing_profile: Path, tmp_path: Path, fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    prepared = _prepare(tmp_path, signing_profile, fernet_key, CELLS)
    protected_path = prepared / "protected.xlsx"
    prompt = (prepared / "prompt.txt").read_text(encoding="utf-8")
    route_path = prepared / "route.json"
    assert read_xlsx_projection(protected_path) == prompt
    assert parse_xlsx_projection(prompt) == PROTECTED
    assert all(
        b"case@example.test" not in part
        for part in read_xlsx_parts(protected_path.read_bytes()).values()
    )
    route = json.loads(route_path.read_bytes())
    assert route["format_version"] == "2.6"
    assert route["document_format"] == "xlsx"
    assert route["xlsx_projection_sha256"] == xlsx_projection_sha256(PROTECTED)

    restored = restore_text(
        json.dumps(PROTECTED, indent=2), route_path,
        signing_profile_dir=signing_profile, local_xlsx=True,
    )
    assert restored.restored_text == serialize_xlsx_projection(CELLS)
    assert restored.xlsx_bytes is not None
    restored_path = tmp_path / "restored.xlsx"
    restored_path.write_bytes(restored.xlsx_bytes)
    assert read_xlsx_projection(restored_path) == restored.restored_text


@pytest.mark.parametrize("cells", [
    [("A1", "RU текст"), ("D1", "00123"), *PROTECTED[2:]],
    [*PROTECTED[:2], PROTECTED[3]],
    [*PROTECTED[:-1], ("B2", "Changed [EMAIL_1]")],
])
def test_xlsx_changes_are_refused_before_manifest(
    cells: list[tuple[str, str]], signing_profile: Path, tmp_path: Path,
    fernet_key: bytes, monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepared = _prepare(tmp_path, signing_profile, fernet_key, CELLS)

    def unexpected_manifest(*_args: object) -> bytes:
        pytest.fail("Changed projection reached the manifest")

    monkeypatch.setattr("allonym.restore.read_signed_manifest", unexpected_manifest)
    with pytest.raises(RestoreStrictError):
        restore_text(
            serialize_xlsx_projection(cells), prepared / "route.json",
            strict=False, signing_profile_dir=signing_profile, local_xlsx=True,
        )


def test_xlsx_route_refuses_plain_restore(
    signing_profile: Path, tmp_path: Path, fernet_key: bytes,
) -> None:
    prepared = _prepare(tmp_path, signing_profile, fernet_key, CELLS)
    with pytest.raises(InputError):
        restore_text(
            serialize_xlsx_projection(PROTECTED), prepared / "route.json",
            signing_profile_dir=signing_profile,
        )


def test_xlsx_delimiters_prevent_all_exports(
    signing_profile: Path, tmp_path: Path, fernet_key: bytes,
) -> None:
    out_dir = tmp_path / "prepared"
    result = prepare_pipeline(
        serialize_xlsx_projection([("A1", "literal [EMAIL_1]")]),
        "local:xlsx", RoutingConfig(), fernet_key, out_dir,
        signing_profile_dir=signing_profile, local_xlsx=True,
    )
    assert result.status == ProcessingStatus.BLOCKED
    assert not out_dir.exists()


def test_xlsx_detected_cross_cell_value_never_exports(
    signing_profile: Path, tmp_path: Path, fernet_key: bytes,
) -> None:
    out_dir = tmp_path / "prepared"
    cells = [("A1", "8 999"), ("B1", "123 45 67")]
    result = prepare_pipeline(
        serialize_xlsx_projection(cells),
        "local:xlsx", RoutingConfig(), fernet_key, out_dir,
        signing_profile_dir=signing_profile, local_xlsx=True,
    )
    assert result.status == ProcessingStatus.BLOCKED
    assert not out_dir.exists()
