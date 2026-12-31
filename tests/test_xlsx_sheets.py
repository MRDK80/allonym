"""ADR-723 acceptance using independently constructed synthetic workbooks."""

import hashlib
import io
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

from allonym import (
    DetectionError,
    GatewayConfig,
    PrivacyGateway,
    RestoreError,
    StrictTokenError,
)
from tests.conftest import run_cli

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_BOOK = "xl/workbook.xml"
_LINKS = "xl/_rels/workbook.xml.rels"
_SHEET2 = "xl/worksheets/sheet2.xml"
_SHARED = "xl/sharedStrings.xml"
_TYPE_FILE = "[Content_Types].xml"
_SOURCE = [
    [1, "A1", "first@example.test"], [1, "C1", ""],
    [2, "A1", "second@example.test"], [2, "B2", "00123"],
]
_SAFE = [
    [1, "A1", "[EMAIL_2]"], [1, "C1", ""],
    [2, "A1", "[EMAIL_1]"], [2, "B2", "00123"],
]


def _cell(addr: str, text: str) -> str:
    return f'<c r="{addr}" t="inlineStr"><is><t>{text}</t></is></c>'


def _index(addr: str, index: int) -> str:
    return f'<c r="{addr}" t="s"><v>{index}</v></c>'


def _row(number: int, *cells: str) -> str:
    return f'<row r="{number}">{"".join(cells)}</row>'


_ROWS = [
    _row(1, _cell("A1", "first@example.test"), _cell("C1", "")),
    _row(1, _cell("A1", "second@example.test")) + _row(2, _cell("B2", "00123")),
]


def _parts(rows: list[str], shared: str | None = None) -> dict[str, bytes]:
    types: list[str] = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-'
        'package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        f'<Override PartName="/{_BOOK}" ContentType="{_MEDIA}.sheet.main+xml"/>',
    ]
    links = []
    sheets = []
    parts = {
        "_rels/.rels": (
            f'<Relationships xmlns="{_RELS}">'
            f'<Relationship Id="rel" Type="{_OFFICE_REL}/officeDocument"'
            f' Target="{_BOOK}"/></Relationships>'
        ).encode(),
    }
    for i, body in enumerate(rows, start=1):
        target = f"worksheets/sheet{i}.xml"
        sheets.append(f'<sheet name="Sheet{i}" sheetId="{i}" r:id="rSheet{i}"/>')
        links.append(
            f'<Relationship Id="rSheet{i}" Type="{_OFFICE_REL}/worksheet"'
            f' Target="{target}"/>'
        )
        types.append(
            f'<Override PartName="/xl/{target}" ContentType="{_MEDIA}.worksheet+xml"/>'
        )
        parts[f"xl/{target}"] = (
            f'<worksheet xmlns="{_NS}"><sheetData>{body}</sheetData></worksheet>'
        ).encode()
    if shared is not None:
        types.append(
            f'<Override PartName="/{_SHARED}"'
            f' ContentType="{_MEDIA}.sharedStrings+xml"/>'
        )
        links.insert(0, (
            f'<Relationship Id="rStrings" Type="{_OFFICE_REL}/sharedStrings"'
            ' Target="sharedStrings.xml"/>'
        ))
        parts[_SHARED] = shared.encode()
    parts[_BOOK] = (
        f'<workbook xmlns="{_NS}" xmlns:r="{_OFFICE_REL}">'
        f'<sheets>{"".join(sheets)}</sheets></workbook>'
    ).encode()
    # Relationships are resolved by ID, regardless of their physical order.
    parts[_LINKS] = (
        f'<Relationships xmlns="{_RELS}">{"".join(reversed(links))}</Relationships>'
    ).encode()
    parts[_TYPE_FILE] = f'<Types xmlns="{_TYPES}">{"".join(types)}</Types>'.encode()
    return parts


def _zip(parts: dict[str, bytes], method: int = ZIP_STORED) -> bytes:
    data = io.BytesIO()
    with ZipFile(data, "w", compression=method) as archive:
        for name, value in parts.items():
            archive.writestr(name, value)
    return data.getvalue()


def _write(path: Path, parts: dict[str, bytes] | None = None) -> Path:
    path.write_bytes(_zip(parts if parts is not None else _parts(_ROWS)))
    return path


def _inspect(path: Path) -> list[list[str | int]]:
    ns = {"m": _NS}
    with ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read(_BOOK))
        sheets = workbook.findall("m:sheets/m:sheet", ns)
        assert [s.attrib["name"] for s in sheets] == ["Sheet1", "Sheet2"]
        result: list[list[str | int]] = []
        for i in range(1, len(sheets) + 1):
            sheet = ET.fromstring(archive.read(f"xl/worksheets/sheet{i}.xml"))
            for cell in sheet.findall("m:sheetData/m:row/m:c", ns):
                assert cell.attrib["t"] == "inlineStr"
                value = cell.find("m:is/m:t", ns)
                assert value is not None
                result.append([i, cell.attrib["r"], value.text or ""])
    return result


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


def test_multi_sheet_library_round_trip(
    gateway: PrivacyGateway, tmp_path: Path,
) -> None:
    source = _write(tmp_path / "source.xlsx")
    safe = tmp_path / "safe.xlsx"
    prepared = gateway.prepare_xlsx(source, output_path=safe)
    try:
        assert json.loads(prepared.text) == _SAFE == _inspect(safe)
        inputs: tuple[str | Path, ...] = (prepared.text, safe)
        for i, response in enumerate(inputs):
            target = tmp_path / f"result-{i}.xlsx"
            restored = gateway.restore_xlsx(
                response, context=prepared.context, output_path=target,
            )
            assert json.loads(restored.text) == _SOURCE == _inspect(target)
    finally:
        gateway.discard(prepared.context)


def test_multi_sheet_cli_round_trip(
    gateway: PrivacyGateway, signing_profile: Path, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    auth = ("--signing-profile", str(signing_profile))
    source = _write(tmp_path / "source.xlsx")
    work = tmp_path / "prepared"
    assert run_cli("prepare-xlsx", str(source), "--out", str(work), *auth) == 0
    route = work / "route.json"
    data = json.loads(route.read_bytes())
    prompt = (work / "prompt.txt").read_bytes()
    assert data["format_version"] == "2.8"
    assert data["xlsx_projection_sha256"] == hashlib.sha256(prompt).hexdigest()
    assert json.loads(prompt) == _SAFE == _inspect(work / "protected.xlsx")
    for fmt, name in (("json", "prompt.txt"), ("xlsx", "protected.xlsx")):
        target = tmp_path / f"restored-{fmt}.xlsx"
        assert run_cli(
            "restore-xlsx", str(work / name), "--response-format", fmt,
            "--route", str(route), "--out", str(target), *auth,
        ) == 0
        assert _inspect(target) == _SOURCE
    output = capsys.readouterr()
    assert "example.test" not in output.out + output.err


def test_shared_strings_reused_across_sheets(tmp_path: Path) -> None:
    from allonym.xlsx_document import read_xlsx_projection

    table = (
        f'<sst xmlns="{_NS}" count="3" uniqueCount="2">'
        '<si><t>0042</t></si><si><t>Пример</t></si></sst>'
    )
    rows = [_row(1, _index("A1", 0)), _row(1, _index("A1", 1), _index("B1", 0))]
    source = _write(tmp_path / "shared.xlsx", _parts(rows, table))
    assert json.loads(read_xlsx_projection(source)) == [
        [1, "A1", "0042"], [2, "A1", "Пример"], [2, "B1", "0042"],
    ]


def test_changed_sheet_is_refused_before_manifest(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _write(tmp_path / "source.xlsx")
    prepared = gateway.prepare_xlsx(source, output_path=tmp_path / "safe.xlsx")
    try:
        monkeypatch.setattr(
            "allonym.restore.read_signed_manifest",
            lambda *_: pytest.fail("Changed workbook reached its manifest"),
        )
        swapped = [[1, "A1", "[EMAIL_1]"], [1, "C1", ""],
                   [2, "A1", "[EMAIL_2]"], [2, "B2", "00123"]]
        for invalid in (
            swapped, _SAFE[2:] + _SAFE[:2], _SAFE[:2],
            [[address, value] for _, address, value in _SAFE],
            [*_SAFE, [2, "B2", "00123"]],
        ):
            target = tmp_path / "unexpected.xlsx"
            with pytest.raises((StrictTokenError, RestoreError)):
                gateway.restore_xlsx(
                    json.dumps(invalid), context=prepared.context, output_path=target,
                )
            assert not target.exists()
        swapped_rows = [
            _row(1, _cell("A1", "[EMAIL_1]"), _cell("C1", "")),
            _row(1, _cell("A1", "[EMAIL_2]")) + _row(2, _cell("B2", "00123")),
        ]
        changed = _write(tmp_path / "swapped.xlsx", _parts(swapped_rows))
        with pytest.raises(StrictTokenError):
            gateway.restore_xlsx(
                changed, context=prepared.context, output_path=target,
            )
        assert not target.exists()
    finally:
        gateway.discard(prepared.context)


@pytest.mark.parametrize(("part", "source", "change"), [
    (_BOOK, b'name="Sheet2"', b'name="Private1"'),
    (_BOOK, b'name="Sheet2"', b'name="Sheet1"'),
    (_BOOK, b'name="Sheet2"', b'name="Sheet2" state="hidden"'),
    (_BOOK, b'sheetId="2"', b'sheetId="1"'),
    (_BOOK, b'r:id="rSheet2"', b'r:id="rSheet1"'),
    (_LINKS, b'worksheets/sheet2.xml', b'worksheets/sheet1.xml'),
    (_LINKS, b'worksheets/sheet2.xml', b'../sheet2.xml'),
    (_TYPE_FILE, b'/xl/worksheets/sheet2.xml', b'/xl/worksheets/sheet1.xml'),
    (_SHEET2, b'<row r="2">', b'<row r="2" hidden="1">'),
    (_SHEET2, b'<is><t>00123</t></is>', b'<f>1+2</f><v>3</v>'),
    (_SHEET2, b't="inlineStr"><is><t>00123</t></is>', b't="n"><v>123</v>'),
])
def test_bad_second_sheet_blocks_whole_workbook(
    gateway: PrivacyGateway, tmp_path: Path, part: str, source: bytes, change: bytes,
) -> None:
    parts = _parts(_ROWS)
    assert source in parts[part]
    parts[part] = parts[part].replace(source, change, 1)
    workbook = _write(tmp_path / "source.xlsx", parts)
    original = workbook.read_bytes()
    out = tmp_path / "protected.xlsx"
    with pytest.raises(DetectionError) as err:
        gateway.prepare_xlsx(workbook, output_path=out)
    assert err.value.status == "BLOCKED"
    assert workbook.read_bytes() == original and not out.exists()
    assert not list((tmp_path / "work").rglob("*"))


def test_xlsx_sheet_limit_and_orphan_parts(tmp_path: Path) -> None:
    from allonym.xlsx_document import XlsxError, read_xlsx_projection

    rows = [_row(1, _cell("A1", "safe"))] * 8
    source = _write(tmp_path / "source.xlsx", _parts(rows))
    assert json.loads(read_xlsx_projection(source)) == [
        [n, "A1", "safe"] for n in range(1, 9)
    ]
    orphan = _parts(rows[:1])
    orphan[_SHEET2] = orphan["xl/worksheets/sheet1.xml"]
    for parts in (_parts(rows + rows[:1]), orphan, _parts([rows[0], ""])):
        _write(source, parts)
        with pytest.raises(XlsxError):
            read_xlsx_projection(source)


def test_xlsx_expanded_shared_text_budget(tmp_path: Path) -> None:
    from allonym.xlsx_document import XlsxError, read_xlsx_projection

    each = "я" * 2048
    body = "".join(_row(i, _index(f"A{i}", 0)) for i in range(1, 65))

    def shared(count: int) -> str:
        return (f'<sst xmlns="{_NS}" count="{count}" uniqueCount="1">'
                f'<si><t>{each}</t></si></sst>')

    source = _write(tmp_path / "exact.xlsx", _parts([body, body], shared(128)))
    data = json.loads(read_xlsx_projection(source))
    assert len(data) == 128
    assert sum(len(value.encode()) for _, _, value in data) == 524288
    for parts in (
        _parts([body, body + _row(65, _index("A65", 0))], shared(129)),
        _parts([body, body], shared(127)),
        _parts([body, body], shared(64)),
        _parts([body, _row(1, _index("A1", 1))], shared(65)),
    ):
        _write(source, parts)
        with pytest.raises(XlsxError):
            read_xlsx_projection(source)


def _column(i: int) -> str:
    q, r = divmod(i, 26)
    return (chr(64 + q) if q else "") + chr(65 + r)


def test_xlsx_cell_budget_across_sheets(tmp_path: Path) -> None:
    from allonym.xlsx_document import XlsxError, read_xlsx_projection

    body = "".join(
        _row(i, *(_cell(f"{_column(j)}{i}", "x") for j in range(64)))
        for i in range(1, 65)
    )
    source = _write(tmp_path / "exact.xlsx", _parts([body, body]))
    assert len(json.loads(read_xlsx_projection(source))) == 8192
    _write(source, _parts([body, body + _row(65, _cell("A65", ""))]))
    with pytest.raises(XlsxError):
        read_xlsx_projection(source)


def test_xlsx_xml_element_budget_across_parts(tmp_path: Path) -> None:
    from allonym.xlsx_document import XlsxError, read_xlsx_projection

    values = [f"v{i}" for i in range(8192)]
    shared = (
        f'<sst xmlns="{_NS}">' + "".join(f"<si><t>{v}</t></si>" for v in values)
        + "</sst>"
    )

    def sheets(row_count: int) -> list[str]:
        rows_per_sheet = [row_count // 8 + int(i < row_count % 8) for i in range(8)]
        result = []
        for i, count in enumerate(rows_per_sheet):
            cursor = 1024 * i
            rows = []
            for row in range(1, count + 1):
                width = 2 if row <= 1024 - count else 1
                rows.append(_row(row, *(
                    _index(f"{_column(col)}{row}", cursor + col)
                    for col in range(width)
                )))
                cursor += width
            assert cursor == 1024 * (i + 1)
            result.append("".join(rows))
        return result

    # Each shared string and cell uses two elements. Each row uses one.
    parts = _parts(sheets(8192), shared)
    used = sum(len(list(ET.fromstring(data).iter())) for data in parts.values())
    rows = 8192 - (used - 40000)
    exact = _parts(sheets(rows), shared)
    elements = sum(len(list(ET.fromstring(data).iter())) for data in exact.values())
    assert elements == 40000
    source = _write(tmp_path / "exact.xlsx", exact)
    assert len(json.loads(read_xlsx_projection(source))) == 8192
    _write(source, _parts(sheets(rows + 1), shared))
    with pytest.raises(XlsxError):
        read_xlsx_projection(source)


def test_xlsx_zip_xml_and_control_budgets(tmp_path: Path) -> None:
    from allonym.xlsx_document import XlsxError, read_xlsx_projection

    source = tmp_path / "source.xlsx"
    parts = _parts(_ROWS)
    parts[_BOOK] = parts[_BOOK].ljust(16384)
    _write(source, {**parts, _BOOK: parts[_BOOK] + b" "})
    with pytest.raises(XlsxError):
        read_xlsx_projection(source)
    for method in (ZIP_STORED, ZIP_DEFLATED):
        used = (len(_zip(parts)) if method == ZIP_STORED
                else sum(map(len, parts.values())))
        padding = 2 * 1024 * 1024 - used
        exact = {**parts, _SHEET2: parts[_SHEET2] + b" " * padding}
        source.write_bytes(_zip(exact, method))
        assert json.loads(read_xlsx_projection(source)) == _SOURCE
        exact[_SHEET2] += b" "
        source.write_bytes(_zip(exact, method))
        with pytest.raises(XlsxError):
            read_xlsx_projection(source)


def test_xlsx_json_byte_limit_across_sheets() -> None:
    from allonym.xlsx_document import XlsxError, parse_xlsx_projection

    values: list[list[int | str]] = [
        [sheet, f"A{i}", '"' * 4096] for sheet in (1, 2) for i in range(1, 65)
    ]
    excess = len(json.dumps(values, separators=(",", ":"))) - 1024 * 1024
    last = '"' * (4096 - ((excess + 1) // 2)) + "x" * (excess % 2)
    values[-1][-1] = last
    exact = json.dumps(values, separators=(",", ":"))
    assert len(exact) == 1024 * 1024
    assert len(parse_xlsx_projection(exact)) == 128
    values[-1][-1] = last + "x"
    with pytest.raises(XlsxError):
        parse_xlsx_projection(json.dumps(values, separators=(",", ":")))


@pytest.mark.parametrize("record", [
    [True, "A1", "str"], [1.0, "A1", "str"], [9, "A1", "str"],
    ["1", "A1", "str"], [1, "A1", 123], [1, "Sheet1!A1", "str"],
    [2, "A1", "str", "extra"],
])
def test_xlsx_multi_projection_rejects_noncanonical_records(
    record: list[object],
) -> None:
    from allonym.xlsx_document import XlsxError, parse_xlsx_projection

    with pytest.raises(XlsxError):
        parse_xlsx_projection(json.dumps([record, [2, "A2", "other"]]))


def test_new_layout_does_not_restore_under_2_6(
    gateway: PrivacyGateway, tmp_path: Path, signing_profile: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym.artifact_signing import sign_route, signature_path
    from allonym.signing_keys import SigningKeys

    prepared = gateway.prepare_xlsx(
        _write(tmp_path / "source.xlsx"), output_path=tmp_path / "safe.xlsx",
    )
    try:
        path = prepared.context._route_path
        route = json.loads(path.read_bytes())
        route["format_version"] = "2.6"
        raw = json.dumps(route).encode()
        path.write_bytes(raw)
        signature_path(path).write_bytes(sign_route(SigningKeys(signing_profile), raw))
        monkeypatch.setattr(
            "allonym.restore.read_signed_manifest",
            lambda *_: pytest.fail("Wrong layout version reached manifest access"),
        )
        with pytest.raises(StrictTokenError):
            gateway.restore_xlsx(
                prepared.text, context=prepared.context,
                output_path=tmp_path / "no.xlsx",
            )
        assert not (tmp_path / "no.xlsx").exists()
    finally:
        gateway.discard(prepared.context)


def test_reconstructed_book_must_fit_before_export(
    gateway: PrivacyGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from allonym.xlsx_document import verified_xlsx_bytes

    source = _write(tmp_path / "source.xlsx")
    budget = len(verified_xlsx_bytes(json.dumps(_SAFE)))
    rebuilt = len(verified_xlsx_bytes(json.dumps(_SOURCE)))
    assert source.stat().st_size <= budget < rebuilt
    monkeypatch.setattr("allonym._ooxml_package.MAX_PACKAGE_BYTES", budget)
    target = tmp_path / "protected.xlsx"
    with pytest.raises(DetectionError) as err:
        gateway.prepare_xlsx(source, output_path=target)
    assert err.value.status == "BLOCKED"
    assert not target.exists() and not list((tmp_path / "work").rglob("*"))
