"""ADR-722. Compare logical blocks independently of the product reader."""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from allonym import DetectionError, GatewayConfig, PrivacyGateway, StrictTokenError
from allonym.docx_package import write_docx_parts
from tests.conftest import run_cli
from tests.test_docx_xml import _with_body

_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_HEADER = "<w:p><w:r><w:t>Заказ</w:t></w:r></w:p>"
_EMAIL = "<w:p><w:r><w:t>case@</w:t></w:r><w:r><w:t>example.test</w:t></w:r></w:p>"
_NOTE = '<w:p><w:r><w:t xml:space="preserve"> A &amp; B </w:t></w:r></w:p>'
_LINES = "Заказ\ncase@example.test\n\n A & B \n\n\n42"
_SAFE = _LINES.replace("case@example.test", "[EMAIL_1]")


def _row(*paragraphs: str) -> str:
    return "<w:tr>" + "".join(f"<w:tc>{p}</w:tc>" for p in paragraphs) + "</w:tr>"


def _table(rows: str) -> str:
    return f"<w:tbl>{rows}</w:tbl>"


_FIRST = _table(_row(_EMAIL, "<w:p/>") + _row(_NOTE, "<w:p/>"))
_LAST = _table(_row("<w:p><w:r><w:t>42</w:t></w:r></w:p>"))
_BODY = _HEADER + _FIRST + "<w:p/>" + _LAST


def _source(path: Path, body: str = _BODY) -> Path:
    path.write_bytes(write_docx_parts(_with_body(body)))
    return path


def _assert_blocks(path: Path, email: str) -> None:
    with ZipFile(path) as archive:
        data = archive.read("word/document.xml")
    body = ET.fromstring(data)[0]
    assert [b.tag for b in body] == [_NS + t for t in ("p", "tbl", "p", "tbl")]
    assert "".join(body[0].itertext()) == "Заказ"
    assert not list(body[2].itertext())
    for block, expected in (
        (body[1], [[email, ""], [" A & B ", ""]]),
        (body[3], [["42"]]),
    ):
        assert block[0].tag == _NS + "tblGrid"
        assert len(block[0]) == len(expected[0])
        assert [["".join(c.itertext()) for c in r] for r in block[1:]] == expected
        for row in block[1:]:
            assert row.tag == _NS + "tr"
            for cell in row:
                assert cell.tag == _NS + "tc" and len(cell) == 1
                assert cell[0].tag == _NS + "p"
    if email == "[EMAIL_1]":
        assert b"example.test" not in data


@pytest.fixture()
def gateway(
    signing_profile: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    fernet_key: bytes,
) -> PrivacyGateway:
    monkeypatch.setattr("allonym.cli.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    return PrivacyGateway(GatewayConfig(
        signing_profile_dir=signing_profile, workspace_dir=tmp_path / "work",
        strict=False,
    ))


def test_table_library_round_trip(gateway: PrivacyGateway, tmp_path: Path) -> None:
    source = _source(tmp_path / "in.docx")
    protected = tmp_path / "protected.docx"
    prepared = gateway.prepare_docx(source, output_path=protected)
    try:
        assert prepared.text == _SAFE
        _assert_blocks(protected, "[EMAIL_1]")
        responses: tuple[Path | str, ...] = (protected, prepared.text)
        for index, response in enumerate(responses):
            out = tmp_path / f"result-{index}.docx"
            result = gateway.restore_docx(
                response, context=prepared.context, output_path=out,
            )
            assert result.text == _LINES
            _assert_blocks(out, "case@example.test")
    finally:
        gateway.discard(prepared.context)


def test_same_text_changed_layout_refused_before_manifest(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    prepared = gateway.prepare_docx(
        _source(tmp_path / "in.docx"), output_path=tmp_path / "safe.docx",
    )
    try:
        monkeypatch.setattr(
            "allonym.restore.read_signed_manifest",
            lambda *_: pytest.fail("Layout must be checked before manifest access"),
        )
        safe = "<w:p><w:r><w:t>[EMAIL_1]</w:t></w:r></w:p>"
        four = (safe, "<w:p/>", _NOTE, "<w:p/>")
        for changed in ("".join(four), _table(_row(*four))):
            path = _source(tmp_path / "changed.docx", _BODY.replace(_FIRST, changed))
            out = tmp_path / "refused.docx"
            with pytest.raises(StrictTokenError):
                gateway.restore_docx(path, context=prepared.context, output_path=out)
            assert not out.exists()
    finally:
        gateway.discard(prepared.context)


def test_table_cli_routes(
    gateway: PrivacyGateway, signing_profile: Path, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = _source(tmp_path / "in.docx")
    workspace = tmp_path / "prepared"
    auth = ("--signing-profile", str(signing_profile))
    assert run_cli("prepare-docx", str(source), "--out", str(workspace), *auth) == 0
    route_path = workspace / "route.json"
    route = json.loads(route_path.read_bytes())
    assert route["format_version"] == "2.7"
    assert route["docx_layout"] == ["p", [2, 2], "p", [1, 1]]
    assert b"example.test" not in route_path.read_bytes()
    assert (workspace / "prompt.txt").read_bytes() == _SAFE.encode()
    _assert_blocks(workspace / "protected.docx", "[EMAIL_1]")
    for fmt, name in (("text", "prompt.txt"), ("docx", "protected.docx")):
        out = tmp_path / f"{fmt}.docx"
        assert run_cli(
            "restore-docx", str(workspace / name), "--response-format", fmt,
            "--route", str(route_path), "--out", str(out), *auth,
        ) == 0
        _assert_blocks(out, "case@example.test")
    captured = capsys.readouterr()
    assert "example.test" not in captured.out + captured.err


@pytest.mark.parametrize("table", [
    _table(_row(_EMAIL) + _row(_EMAIL, _NOTE)),
    _table(_row(_FIRST)),
    _table(_row(_EMAIL + _NOTE)),
    _table(_row("<w:tcPr><w:gridSpan w:val='2'/></w:tcPr>" + _EMAIL)),
    _table(_row("<w:tcPr><w:vMerge/></w:tcPr>" + _EMAIL)),
    _table(_row("")),
    _table(_row(*(["<w:p/>"] * 65))),
    _table("<w:tblGrid><w:gridCol/></w:tblGrid>" + _row(_EMAIL, _NOTE)),
    _table("<w:tblGrid><w:gridCol w:w='10'/></w:tblGrid>" + _row(_EMAIL)),
    _table(_row(_EMAIL) + "<w:tr/>"),
    _table(_row(_EMAIL.replace("<w:r>", "<w:r><w:rPr><w:vanish/></w:rPr>"))),
    _table(_row(_EMAIL) + "<w:tr w:hidden='1'><w:tc><w:p/></w:tc></w:tr>"),
])
def test_bad_table_never_exports(
    gateway: PrivacyGateway, tmp_path: Path, table: str,
) -> None:
    source = _source(tmp_path / "in.docx", _BODY + table)
    original = source.read_bytes()
    out = tmp_path / "out.docx"
    with pytest.raises(DetectionError) as err:
        gateway.prepare_docx(source, output_path=out)
    assert err.value.status == "BLOCKED"
    assert source.read_bytes() == original and not out.exists()
    assert not list((tmp_path / "work").rglob("*"))


def test_table_counts_apply_to_entire_document() -> None:
    from allonym.docx_xml import DocxXmlError, read_docx_blocks, write_docx_xml

    wide = _row(*(["<w:p/>"] * 64))
    body = _HEADER + _table(wide * 31) + _table(_row("<w:p/>") * 15)
    values, layout = read_docx_blocks(_with_body(body))
    assert len(values) == 2000 and layout == (None, (31, 64), (15, 1))
    assert read_docx_blocks(write_docx_xml(values, layout)) == (values, layout)
    for extra in ("<w:p/>", _LAST):
        with pytest.raises(DocxXmlError):
            read_docx_blocks(_with_body(body + extra))

    def fragments(n: int) -> str:
        return "<w:p><w:r>" + "<w:t>X</w:t>" * n + "</w:r></w:p>"

    # One fragment in the standalone heading. Count both cells as well.
    for count in (7999, 8000):
        xml = _HEADER + _table(_row(fragments(8000), fragments(count)))
        if count == 7999:
            assert read_docx_blocks(_with_body(xml))[1] == (None, (1, 2))
        else:
            with pytest.raises(DocxXmlError):
                read_docx_blocks(_with_body(xml))


def test_table_byte_and_character_limits() -> None:
    from allonym.docx_xml import DocxXmlError, read_docx_blocks, write_docx_xml

    # 32 lines, including 31 LF bytes, exactly 512 KiB of UTF-8.
    values = ["я" * 8192] * 31 + ["x" * (16384 - 31)]
    layout = ((1, 32),)
    assert read_docx_blocks(write_docx_xml(values, layout)) == (values, layout)
    with pytest.raises(DocxXmlError):
        write_docx_xml([*values[:-1], values[-1] + "x"], layout)
    for length in (16384, 16385):
        xml = _table(_row("<w:p><w:r><w:t>" + "x" * length + "</w:t></w:r></w:p>"))
        if length == 16384:
            assert read_docx_blocks(_with_body(xml))[0] == ["x" * length]
        else:
            with pytest.raises(DocxXmlError):
                read_docx_blocks(_with_body(xml))


def test_invalid_layout_refused_before_manifest(
    gateway: PrivacyGateway, tmp_path: Path, signing_profile: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym import IntegrityError
    from allonym.artifact_signing import sign_route, signature_path
    from allonym.signing_keys import SigningKeys

    prepared = gateway.prepare_docx(
        _source(tmp_path / "in.docx"), output_path=tmp_path / "safe.docx",
    )
    try:
        monkeypatch.setattr(
            "allonym.restore.read_signed_manifest",
            lambda *_: pytest.fail("Invalid layout reached manifest access"),
        )
        route = prepared.context._route_path
        original = json.loads(route.read_bytes())
        keys = SigningKeys(signing_profile)
        out = tmp_path / "refused.docx"
        for layout in (
            None, [], ["p"] * 7, ["p", [1, 5]], [[8, 1]], [[True, 7]], [[1, 7.0]],
            [[-1, -7]], [[0, 1], [1, 7]], [[1, 7, 0]], ["P", [1, 6]], [[2001, 1]],
            [[1, 65]], {"rows": 1, "columns": 7}, ["p"] * 2001,
        ):
            raw = json.dumps({**original, "docx_layout": layout}).encode()
            route.write_bytes(raw)
            signature_path(route).write_bytes(sign_route(keys, raw))
            with pytest.raises(IntegrityError):
                gateway.restore_docx(
                    prepared.text, context=prepared.context, output_path=out,
                )
            assert not out.exists()
        for version in ("2.5", "2.7", "2.8"):
            data = {**original, "format_version": version}
            if version == "2.7":
                del data["docx_layout"]
            raw = json.dumps(data).encode()
            route.write_bytes(raw)
            signature_path(route).write_bytes(sign_route(keys, raw))
            with pytest.raises(IntegrityError):
                gateway.restore_docx(
                    prepared.text, context=prepared.context, output_path=out,
                )
            assert not out.exists()
    finally:
        gateway.discard(prepared.context)


def test_old_route_rejects_table_with_same_text(
    gateway: PrivacyGateway, tmp_path: Path,
) -> None:
    plain = _source(tmp_path / "in.docx", _HEADER)
    prepared = gateway.prepare_docx(plain, output_path=tmp_path / "safe.docx")
    try:
        route = json.loads(prepared.context._route_path.read_bytes())
        assert route["format_version"] == "2.5" and "docx_layout" not in route
        changed = _source(tmp_path / "changed.docx", _table(_row(_HEADER)))
        out = tmp_path / "refused.docx"
        with pytest.raises(StrictTokenError):
            gateway.restore_docx(changed, context=prepared.context, output_path=out)
        assert not out.exists()
    finally:
        gateway.discard(prepared.context)


def test_output_reparse_checks_shape(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym import docx_document

    source = _source(tmp_path / "in.docx")

    def flattened(values: list[str], layout: object) -> dict[str, bytes]:
        from allonym.docx_xml import write_docx_xml

        return write_docx_xml(values)

    monkeypatch.setattr(docx_document, "write_docx_xml", flattened)
    out = tmp_path / "out.docx"
    with pytest.raises(DetectionError) as err:
        gateway.prepare_docx(source, output_path=out)
    assert err.value.status == "BLOCKED"
    assert not out.exists() and not list((tmp_path / "work").rglob("*"))


@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2"])
def test_layout_forbidden_on_legacy_routes(
    version: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym.models import ConfigurationError
    from allonym.restore import restore_text

    route = tmp_path / "route.json"
    route.write_text(json.dumps({
        "format_version": version, "docx_layout": [[1, 1]],
        "manifest_path": "manifest.json",
    }), encoding="utf-8")
    monkeypatch.setattr(
        "allonym.restore._resolve_manifest_path",
        lambda *_: pytest.fail("Legacy routes cannot contain a table layout"),
    )
    with pytest.raises(ConfigurationError):
        restore_text("sample", route, legacy_unsigned=True)


@pytest.mark.parametrize("field", [
    "xlsx_projection_sha256", "csv_table_sha256", "tsv_table_sha256",
])
def test_mixed_docx_route_is_refused(
    gateway: PrivacyGateway, signing_profile: Path, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, field: str,
) -> None:
    from allonym import IntegrityError
    from allonym.artifact_signing import sign_route, signature_path
    from allonym.signing_keys import SigningKeys

    prepared = gateway.prepare_docx(
        _source(tmp_path / "in.docx"), output_path=tmp_path / "safe.docx",
    )
    try:
        route = prepared.context._route_path
        raw = json.dumps({**json.loads(route.read_bytes()), field: "0" * 64}).encode()
        route.write_bytes(raw)
        signature_path(route).write_bytes(sign_route(SigningKeys(signing_profile), raw))
        monkeypatch.setattr(
            "allonym.restore.read_signed_manifest",
            lambda *_: pytest.fail("Mixed formats reached manifest access"),
        )
        out = tmp_path / "out.docx"
        with pytest.raises(IntegrityError):
            gateway.restore_docx(
                prepared.text, context=prepared.context, output_path=out,
            )
        assert not out.exists()
    finally:
        gateway.discard(prepared.context)


def test_rebuilt_source_must_fit_before_export(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym.docx_document import verified_docx_bytes

    source = _source(tmp_path / "in.docx", _table(_row(_EMAIL)))
    # Adding a canonical grid costs more bytes than replacing the email saves.
    # A reduced ZIP budget isolates the same boundary without a 2 MiB fixture.
    layout = ((1, 1),)
    budget = len(verified_docx_bytes("[EMAIL_1]", layout))
    assert source.stat().st_size <= budget
    assert len(verified_docx_bytes("case@example.test", layout)) > budget
    monkeypatch.setattr("allonym._ooxml_package.MAX_PACKAGE_BYTES", budget)
    out = tmp_path / "safe.docx"
    with pytest.raises(DetectionError) as err:
        gateway.prepare_docx(source, output_path=out)
    assert err.value.status == "BLOCKED"
    assert not out.exists() and not list((tmp_path / "work").rglob("*"))


def test_table_xml_element_limit() -> None:
    from allonym.docx_xml import DocxXmlError, read_docx_blocks

    # Eight elements in control parts and document/body. Each 1x1 table
    # adds four structural elements plus two per run. Keep fragments < 16k.
    run = "<w:r><w:t>X</w:t></w:r>"
    full = _table(_row("<w:p>" + run * 8 + "</w:p>"))
    last = _table(_row("<w:p>" + run * 4 + "</w:p>"))
    body = full * 1999 + last
    values, layout = read_docx_blocks(_with_body(body))
    assert len(layout) == len(values) == 2000 and values[-1] == "XXXX"
    with pytest.raises(DocxXmlError, match="element or depth"):
        read_docx_blocks(_with_body(body.replace("</w:r>", "<w:t/></w:r>", 1)))


def test_table_zip_and_xml_budgets_are_inclusive() -> None:
    from zipfile import ZIP_DEFLATED, ZIP_STORED

    from allonym.docx_package import DocxPackageError, read_docx_parts
    from allonym.docx_xml import read_docx_blocks
    from tests.test_docx_package import _archive

    parts = _with_body(_LAST)
    document = "word/document.xml"
    budget = 2 * 1024 * 1024
    for control in ("[Content_Types].xml", "_rels/.rels"):
        parts[control] = parts[control].ljust(16384)
        too_big = {**parts, control: parts[control] + b" "}
        with pytest.raises(DocxPackageError):
            read_docx_parts(_archive(too_big))

    for compressed in (True, False):
        used = sum(map(len, parts.values())) if compressed else len(_archive(parts))
        padded = {**parts, document: parts[document] + b" " * (budget - used)}
        method = ZIP_DEFLATED if compressed else ZIP_STORED
        payload = _archive(padded, method=method)
        if compressed:
            assert sum(map(len, padded.values())) == budget
        else:
            assert len(payload) == budget
        assert read_docx_blocks(read_docx_parts(payload)) == (["42"], ((1, 1),))
        padded[document] += b" "
        with pytest.raises(DocxPackageError):
            read_docx_parts(
                _archive(padded, method=method)
            )
