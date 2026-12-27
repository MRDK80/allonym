"""ADR-599 XML validation and exact coordinate round trips with synthetic parts."""

from __future__ import annotations

import pytest

from allonym.xlsx_xml import (
    XlsxXmlError,
    read_xlsx_xml,
    validate_xlsx_cells,
    write_xlsx_xml,
)

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_TYPES = "[Content_Types].xml"
_ROOT_RELS = "_rels/.rels"
_WORKBOOK = "xl/workbook.xml"
_RELATIONSHIPS = "xl/_rels/workbook.xml.rels"
_WORKSHEET = "xl/worksheets/sheet1.xml"
_SHARED = "xl/sharedStrings.xml"


def _with_data(rows: str) -> dict[str, bytes]:
    parts = write_xlsx_xml([("A1", "sample")])
    parts[_WORKSHEET] = (
        f'<worksheet xmlns="{_NS}"><sheetData>{rows}</sheetData></worksheet>'
    ).encode()
    return parts


def _with_shared(rows: str, table: str) -> dict[str, bytes]:
    parts = _with_data(rows)
    parts[_TYPES] = parts[_TYPES].replace(
        b"</Types>",
        (
            b'<Override PartName="/xl/sharedStrings.xml" ContentType='
            b'"application/vnd.openxmlformats-officedocument.spreadsheetml'
            b'.sharedStrings+xml"/></Types>'
        ),
    )
    parts[_RELATIONSHIPS] = parts[_RELATIONSHIPS].replace(
        b"</Relationships>",
        (
            b'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/'
            b'officeDocument/2006/relationships/sharedStrings"'
            b' Target="sharedStrings.xml"/></Relationships>'
        ),
    )
    parts[_SHARED] = table.encode()
    return parts


def test_inline_round_trip_preserves_sparse_cells_and_exact_strings() -> None:
    cells = [
        ("A1", "00123"),
        ("C1", ""),
        ("B25", "  RU: текст & <> "),
        ("BL2000", 'EN: "sample" é\u0301'),
    ]
    parts = write_xlsx_xml(cells)
    assert parts.keys() == {_TYPES, _ROOT_RELS, _WORKBOOK, _RELATIONSHIPS, _WORKSHEET}
    assert read_xlsx_xml(parts) == cells
    assert b'xml:space="preserve"' in parts[_WORKSHEET]
    assert b"&amp; &lt;&gt;" in parts[_WORKSHEET]
    assert write_xlsx_xml(cells) == parts


def test_shared_strings_round_trip_to_inline() -> None:
    parts = _with_shared(
        '<row r="1"><c r="A1" t="s"><v>0</v></c>'
        '<c r="C1" t="s"><v>0</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>1</v></c></row>',
        f'<sst xmlns="{_NS}" count="3" uniqueCount="2">'
        '<si><t xml:space="preserve"> 00123</t></si><si><t/></si></sst>',
    )
    cells = [("A1", " 00123"), ("C1", " 00123"), ("A2", "")]
    assert read_xlsx_xml(parts) == cells
    assert read_xlsx_xml(write_xlsx_xml(cells)) == cells


@pytest.mark.parametrize(
    "rows",
    [
        '<row r="1" hidden="1"><c r="A1" t="inlineStr"><is><t>v</t></is></c></row>',
        '<row r="1"><c r="A1" s="1" t="inlineStr"><is><t>v</t></is></c></row>',
        '<row r="1"><c r="A1"><v>99</v></c></row>',
        '<row r="1"><c r="A1" t="b"><v>1</v></c></row>',
        '<row r="1"><c r="A1" t="d"><v>2026-01-01</v></c></row>',
        '<row r="1"><c r="A1" t="e"><v>#N/A</v></c></row>',
        '<row r="1"><c r="A1" t="str"><f>1</f><v>1</v></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"><f>1</f><is><t>v</t></is></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"><is><r><t>v</t></r></is></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"><is><t> v</t></is></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"><is><t>v&#xA;w</t></is></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"><is><t>v</t>x</is></c></row>',
        '<row r="1"><c r="A2" t="inlineStr"><is><t>v</t></is></c></row>',
        '<row r="1"><c r="A01" t="inlineStr"><is><t>v</t></is></c></row>',
        '<row r="1"><c r="BM1" t="inlineStr"><is><t>v</t></is></c></row>',
        '<row r="2001"><c r="A2001" t="inlineStr"><is><t>v</t></is></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"/></row>',
        '<row r="1"><c r="A1" t="s"><v>0</v></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"><is><t>v</t></is></c></row>'
        '<row r="1"><c r="B1" t="inlineStr"><is><t>w</t></is></c></row>',
        '<row r="1"><c r="B1" t="inlineStr"><is><t>v</t></is></c>'
        '<c r="A1" t="inlineStr"><is><t>w</t></is></c></row>',
        '<row r="1"><c r="A1" t="inlineStr"><is><t>v</t></is></c>'
        '<c r="A1" t="inlineStr"><is><t>w</t></is></c></row>',
    ],
)
def test_refuses_unsupported_cells_and_inconsistent_coordinates(rows: str) -> None:
    with pytest.raises(XlsxXmlError):
        read_xlsx_xml(_with_data(rows))


@pytest.mark.parametrize(
    ("part", "source", "replacement"),
    [
        (_TYPES, b"application/xml", b"text/plain"),
        (_TYPES, b"/xl/workbook.xml", b"/xl/other.xml"),
        (_ROOT_RELS, b'Target=', b'TargetMode="External" Target='),
        (_ROOT_RELS, b'xl/workbook.xml', b'/xl/workbook.xml'),
        (_RELATIONSHIPS, b"worksheets/sheet1.xml", b"worksheets/sheet2.xml"),
        (_WORKBOOK, b'Sheet1', b'Sheet2'),
        (_WORKBOOK, b'<sheet name', b'<sheet state="hidden" name'),
        (_WORKBOOK, b'r:id="rId1"', b'r:id="other"'),
        (_WORKBOOK, b'</sheets>', b'<sheet sheetId="2"/></sheets>'),
        (_WORKBOOK, b'<workbook ', b'<workbook arbitrary="extra" '),
        (_WORKSHEET, b"<sheetData>", b"<cols/><sheetData>"),
        (_WORKSHEET, b"</worksheet>", b"<mergeCells/></worksheet>"),
        (_WORKSHEET, b"<sheetData>", b"<?sample meta?><sheetData>"),
        (_WORKSHEET, b"<sheetData>", b"<!-- meta --><sheetData>"),
        (_WORKSHEET, b"<t>v</t>", b"<t><![CDATA[v]]></t>"),
        (_WORKSHEET, b"<t>v</t>", b"<t>&unknown;</t>"),
        (_WORKSHEET, b"<t>v</t>", b"<t>\xff</t>"),
        (_WORKSHEET, b"?>", b"?><!DOCTYPE worksheet>"),
        (_WORKSHEET, b"1.0", b"1.1"),
        (_WORKSHEET, b"UTF-8", b"ISO-8859-1"),
    ],
)
def test_refuses_incomplete_opc_graph_and_extra_xml(
    part: str, source: bytes, replacement: bytes
) -> None:
    parts = write_xlsx_xml([("A1", "v")])
    assert source in parts[part]
    parts[part] = parts[part].replace(source, replacement, 1)
    with pytest.raises(XlsxXmlError):
        read_xlsx_xml(parts)


@pytest.mark.parametrize(
    ("row", "table"),
    [
        ("1", '<si><t>sample</t></si>'),
        ("01", '<si><t>sample</t></si>'),
        ("0", '<si><t>sample</t></si><si><t>orphan</t></si>'),
        ("0", '<si><t>sample</t></si><si><t>sample</t></si>'),
        ("0", '<si><r><t>sample</t></r></si>'),
        ("0", '<si><t>sample</t><rPh/></si>'),
    ],
)
def test_refuses_invalid_shared_string_values_or_references(
    row: str, table: str
) -> None:
    parts = _with_shared(
        f'<row r="1"><c r="A1" t="s"><v>{row}</v></c></row>',
        f'<sst xmlns="{_NS}">{table}</sst>',
    )
    with pytest.raises(XlsxXmlError):
        read_xlsx_xml(parts)


def test_checks_shared_string_counts_and_expanded_text_limit() -> None:
    rows = "".join(
        f'<row r="{row}"><c r="A{row}" t="s"><v>0</v></c></row>'
        for row in range(1, 130)
    )
    table = (
        f'<sst xmlns="{_NS}" count="129" uniqueCount="1">'
        f'<si><t>{"x" * 4096}</t></si></sst>'
    )
    with pytest.raises(XlsxXmlError, match="limits"):
        read_xlsx_xml(_with_shared(rows, table))
    with pytest.raises(XlsxXmlError, match="usage"):
        read_xlsx_xml(
            _with_shared(
                '<row r="1"><c r="A1" t="s"><v>0</v></c></row>',
                f'<sst xmlns="{_NS}" count="2" uniqueCount="1"><si><t>v</t></si></sst>',
            )
        )



def test_mixed_inline_and_shared_strings_require_omitted_counters() -> None:
    rows = (
        '<row r="1"><c r="A1" t="s"><v>0</v></c>'
        '<c r="B1" t="inlineStr"><is><t>inline</t></is></c></row>'
    )
    table = f'<sst xmlns="{_NS}"><si><t>shared</t></si></sst>'
    assert read_xlsx_xml(_with_shared(rows, table)) == [
        ("A1", "shared"), ("B1", "inline")
    ]
    for counters in ('count="2"', 'uniqueCount="1"', 'count="2" uniqueCount="1"'):
        counted = table.replace("<sst ", f"<sst {counters} ", 1)
        with pytest.raises(XlsxXmlError):
            read_xlsx_xml(_with_shared(rows, counted))


@pytest.mark.parametrize(
    "text",
    [
        "\tvalue", "value\r\nline", "value\u2028line", "value\u200dformat",
        "_x0041_", "word_X0041_", "＠address", " =expression",
        "\u00a0+number", "-text", "invalid\ud800xml", "\ufffe", "x" * 4097,
    ],
)
def test_checks_text_policy_before_writing(text: str) -> None:
    with pytest.raises(XlsxXmlError):
        validate_xlsx_cells([("A1", text)])


def test_refuses_extra_or_oversized_parts() -> None:
    parts = write_xlsx_xml([("A1", "v")])
    with pytest.raises(XlsxXmlError):
        read_xlsx_xml({**parts, "docProps/core.xml": b"<meta/>"})
    with pytest.raises(XlsxXmlError):
        read_xlsx_xml({**parts, _WORKBOOK: b" " * (16 * 1024 + 1)})
    with pytest.raises(XlsxXmlError):
        read_xlsx_xml({**parts, _WORKSHEET: b" " * (2 * 1024 * 1024)})
