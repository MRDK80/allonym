"""Strict, bounded SpreadsheetML XML and cell projection for ADR-599."""

from __future__ import annotations

import re
import unicodedata
from itertools import groupby
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape

from allonym.json_document import DocumentError
from allonym.tabular_document import check_cell

_CONTENT_TYPES = "[Content_Types].xml"
_ROOT_RELS = "_rels/.rels"
_WORKBOOK = "xl/workbook.xml"
_WORKBOOK_RELS = "xl/_rels/workbook.xml.rels"
_WORKSHEET = "xl/worksheets/sheet1.xml"
_SHARED_STRINGS = "xl/sharedStrings.xml"
_CONTROL_PARTS = {_CONTENT_TYPES, _ROOT_RELS, _WORKBOOK, _WORKBOOK_RELS}
_REQUIRED_PARTS = _CONTROL_PARTS | {_WORKSHEET}

_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_XML_SPACE = f"{{{_XML_NS}}}space"
_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'
_XML_WHITESPACE = " \t\r\n"
_REL_MEDIA = "application/vnd.openxmlformats-package.relationships+xml"
_SHEET_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_TYPE_ENTRIES = (
    ("Default", (("Extension", "rels"), ("ContentType", _REL_MEDIA))),
    ("Default", (("Extension", "xml"), ("ContentType", "application/xml"))),
    ("Override", (("PartName", f"/{_WORKBOOK}"),
                  ("ContentType", f"{_SHEET_MEDIA}.sheet.main+xml"))),
    ("Override", (("PartName", f"/{_WORKSHEET}"),
                  ("ContentType", f"{_SHEET_MEDIA}.worksheet+xml"))),
)
_SHARED_TYPE = (
    "Override",
    (("PartName", f"/{_SHARED_STRINGS}"),
     ("ContentType", f"{_SHEET_MEDIA}.sharedStrings+xml")),
)

_MAX_XML_BYTES = 2 * 1024 * 1024
_MAX_CONTROL_BYTES = 16 * 1024
_MAX_TEXT_BYTES = 512 * 1024
_MAX_ROWS = 2_000
_MAX_COLUMNS = 64
_MAX_CELLS = 8_192
_MAX_CELL_LENGTH = 4_096
_MAX_ELEMENTS = 40_000
_MAX_DEPTH = 8

_REL_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,31}")
_COORDINATE = re.compile(r"([A-Z]{1,2})([1-9][0-9]{0,3})")
_UINT = re.compile(r"0|[1-9][0-9]{0,3}")
_OOXML_ESCAPE = re.compile(r"_[xX][0-9a-fA-F]{4}_")


class XlsxXmlError(ValueError):
    """SpreadsheetML is outside the profile; errors omit workbook data."""


def _check_part_sizes(parts: dict[str, bytes]) -> None:
    if parts.keys() not in (_REQUIRED_PARTS, _REQUIRED_PARTS | {_SHARED_STRINGS}):
        raise XlsxXmlError("XLSX XML has unexpected parts.")
    if (
        any(len(parts[name]) > _MAX_CONTROL_BYTES for name in _CONTROL_PARTS)
        or sum(map(len, parts.values())) > _MAX_XML_BYTES
    ):
        raise XlsxXmlError("XLSX XML exceeds the byte limit.")


def _xml_name(name: str) -> str:
    return "{" + name if "}" in name else name


def _reject_markup(*args: object) -> None:
    raise XlsxXmlError("XLSX XML contains unsupported markup.")


def _parse_xml(
    data: bytes, namespaces: tuple[str, ...], budget: int
) -> tuple[ET.Element, int]:
    builder = ET.TreeBuilder()
    parser = expat.ParserCreate("UTF-8", "}")
    depth = 0

    def start(name: str, attributes: dict[str, str]) -> None:
        nonlocal depth, budget
        depth += 1
        budget -= 1
        if budget < 0 or depth > _MAX_DEPTH:
            raise XlsxXmlError("XLSX XML exceeds the element or depth limit.")
        builder.start(_xml_name(name), {_xml_name(k): v for k, v in attributes.items()})

    def end(name: str) -> None:
        nonlocal depth
        builder.end(_xml_name(name))
        depth -= 1

    def declaration(version: str, encoding: str | None, standalone: int) -> None:
        if version != "1.0" or (encoding is not None and encoding.lower() != "utf-8"):
            raise XlsxXmlError("XLSX requires UTF-8 XML 1.0.")

    def namespace_declaration(prefix: str | None, uri: str | None) -> None:
        if uri not in namespaces and (prefix, uri) != ("xml", _XML_NS):
            raise XlsxXmlError("XLSX XML contains an unsupported namespace.")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = builder.data
    parser.XmlDeclHandler = declaration
    parser.StartNamespaceDeclHandler = namespace_declaration
    parser.StartDoctypeDeclHandler = _reject_markup
    parser.ProcessingInstructionHandler = _reject_markup
    parser.CommentHandler = _reject_markup
    parser.StartCdataSectionHandler = _reject_markup
    if b"\0" in data:
        raise XlsxXmlError("XLSX requires UTF-8 XML 1.0.")
    try:
        # The complete part has already been bounded. No partial token reparsing.
        parser.Parse(data, True)
    except expat.ExpatError:
        raise XlsxXmlError("Invalid XLSX XML.") from None
    return builder.close(), budget


def _structural_space(text: str | None) -> bool:
    return not (text or "").strip(_XML_WHITESPACE)


def _shape(
    element: ET.Element,
    tag: str,
    attributes: set[str] | None = None,
    *,
    text_leaf: bool = False,
) -> None:
    if (
        element.tag != tag
        or element.attrib.keys() != (attributes or set())
        or not _structural_space(element.tail)
        or (not text_leaf and not _structural_space(element.text))
        or (text_leaf and len(element))
    ):
        raise XlsxXmlError("XLSX XML contains unexpected structure or attributes.")


def _single(element: ET.Element) -> ET.Element:
    if len(element) != 1:
        raise XlsxXmlError("XLSX XML requires exactly one child in this element.")
    return element[0]


def _check_content_types(root: ET.Element, shared: bool) -> None:
    _shape(root, f"{{{_CT_NS}}}Types")
    expected = (*_TYPE_ENTRIES, _SHARED_TYPE) if shared else _TYPE_ENTRIES
    remaining = {
        (f"{{{_CT_NS}}}{tag}", tuple(sorted(attrs))) for tag, attrs in expected
    }
    for child in root:
        entry = (child.tag, tuple(sorted(child.attrib.items())))
        if (
            entry not in remaining
            or len(child)
            or not _structural_space(child.text)
            or not _structural_space(child.tail)
        ):
            raise XlsxXmlError("XLSX must declare only approved content types.")
        remaining.remove(entry)
    if remaining:
        raise XlsxXmlError("XLSX content types are incomplete.")


def _relationships(root: ET.Element, expected: dict[str, str]) -> dict[str, str]:
    _shape(root, f"{{{_REL_NS}}}Relationships")
    identifiers: dict[str, str] = {}
    seen_ids: set[str] = set()
    for element in root:
        attrs = dict(element.attrib)
        mode = attrs.pop("TargetMode", "Internal")
        identifier = attrs.pop("Id", "")
        kind = attrs.pop("Type", "")
        target = attrs.pop("Target", None)
        if (
            element.tag != f"{{{_REL_NS}}}Relationship"
            or len(element)
            or not _structural_space(element.text)
            or not _structural_space(element.tail)
            or attrs
            or mode != "Internal"
            or not _REL_ID.fullmatch(identifier)
            or identifier in seen_ids
            or kind not in expected
            or kind in identifiers
            or target != expected[kind]
        ):
            raise XlsxXmlError("XLSX contains an unsupported relationship.")
        identifiers[kind] = identifier
        seen_ids.add(identifier)
    if identifiers.keys() != expected.keys():
        raise XlsxXmlError("XLSX relationships are incomplete.")
    return identifiers


def _workbook(root: ET.Element, worksheet_id: str) -> None:
    _shape(root, f"{{{_SHEET_NS}}}workbook")
    sheets = _single(root)
    _shape(sheets, f"{{{_SHEET_NS}}}sheets")
    sheet = _single(sheets)
    attrs = {"name": "Sheet1", "sheetId": "1", f"{{{_OFFICE_REL}}}id": worksheet_id}
    if "state" in sheet.attrib:
        attrs["state"] = "visible"
    _shape(sheet, f"{{{_SHEET_NS}}}sheet", set(attrs))
    if len(sheet) or sheet.attrib != attrs:
        raise XlsxXmlError("XLSX requires one visible Sheet1 worksheet.")


def _coordinate(address: str) -> tuple[int, int]:
    match = _COORDINATE.fullmatch(address)
    if match is None:
        raise XlsxXmlError("XLSX contains an invalid cell address.")
    name, row_digits = match.groups()
    row = int(row_digits)
    column = 0
    for char in name:
        column = column * 26 + ord(char) - ord("A") + 1
    if row > _MAX_ROWS or column > _MAX_COLUMNS:
        raise XlsxXmlError("XLSX cell address exceeds the permitted range.")
    return row, column


def _text_length(value: str) -> int:
    if len(value) > _MAX_CELL_LENGTH:
        raise XlsxXmlError("XLSX cell exceeds the length limit.")
    if _OOXML_ESCAPE.search(value) or any(
        unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        or char in "\ufffe\uffff"
        for char in value
    ):
        raise XlsxXmlError("XLSX cell contains unsupported text.")
    try:
        check_cell(value, "XLSX")
    except DocumentError:
        raise XlsxXmlError("XLSX cell contains unsupported text.") from None
    return len(value.encode())


def validate_xlsx_cells(cells: list[tuple[str, str]]) -> None:
    """Check coordinate order, text policy and limits of a cell projection."""
    if not 1 <= len(cells) <= _MAX_CELLS:
        raise XlsxXmlError("XLSX has an unsupported cell count.")
    previous = (0, 0)
    text_bytes = 0
    has_text = False
    for address, value in cells:
        coordinate = _coordinate(address)
        if coordinate <= previous:
            raise XlsxXmlError("XLSX cell addresses must be strictly ordered.")
        previous = coordinate
        text_bytes += _text_length(value)
        if text_bytes > _MAX_TEXT_BYTES:
            raise XlsxXmlError("XLSX text exceeds the byte limit.")
        has_text = has_text or bool(value.strip())
    if not has_text:
        raise XlsxXmlError("XLSX has no non-whitespace cell text.")


def _text(element: ET.Element) -> str:
    attributes = {_XML_SPACE} if _XML_SPACE in element.attrib else None
    _shape(element, f"{{{_SHEET_NS}}}t", attributes, text_leaf=True)
    value = element.text or ""
    if attributes and element.attrib[_XML_SPACE] != "preserve":
        raise XlsxXmlError("XLSX cell has an unsupported whitespace attribute.")
    if not attributes and value != value.strip():
        raise XlsxXmlError("XLSX edge whitespace requires explicit preservation.")
    return value


def _uint(value: str) -> int:
    if not _UINT.fullmatch(value):
        raise XlsxXmlError("XLSX XML requires a canonical bounded integer.")
    return int(value)


def _shared_strings(root: ET.Element) -> tuple[list[str], int | None]:
    counters = {"count", "uniqueCount"} if root.attrib else None
    _shape(root, f"{{{_SHEET_NS}}}sst", counters)
    if not 1 <= len(root) <= _MAX_CELLS:
        raise XlsxXmlError("XLSX shared string count exceeds the permitted range.")
    if counters and _uint(root.attrib["uniqueCount"]) != len(root):
        raise XlsxXmlError("XLSX shared string counts do not match the workbook.")
    count = _uint(root.attrib["count"]) if counters else None
    values: list[str] = []
    seen: set[str] = set()
    for item in root:
        _shape(item, f"{{{_SHEET_NS}}}si")
        value = _text(_single(item))
        _text_length(value)
        if value in seen:
            raise XlsxXmlError("XLSX shared string table contains duplicate entries.")
        values.append(value)
        seen.add(value)
    return values, count


def _worksheet(
    root: ET.Element, shared: list[str], shared_count: int | None
) -> list[tuple[str, str]]:
    _shape(root, f"{{{_SHEET_NS}}}worksheet")
    data = _single(root)
    _shape(data, f"{{{_SHEET_NS}}}sheetData")
    cells: list[tuple[str, str]] = []
    lengths = [_text_length(value) for value in shared]
    used: set[int] = set()
    references = 0
    previous_row = 0
    text_bytes = 0
    has_text = False
    for row in data:
        _shape(row, f"{{{_SHEET_NS}}}row", {"r"})
        row_number = _uint(row.attrib["r"])
        if not previous_row < row_number <= _MAX_ROWS or not len(row):
            raise XlsxXmlError("XLSX row is empty, out of range or out of order.")
        previous_row = row_number
        previous_column = 0
        for cell in row:
            _shape(cell, f"{{{_SHEET_NS}}}c", {"r", "t"})
            address = cell.attrib["r"]
            actual_row, column = _coordinate(address)
            if actual_row != row_number or column <= previous_column:
                raise XlsxXmlError("XLSX cell address does not match the grid order.")
            previous_column = column
            content = _single(cell)
            kind = cell.attrib["t"]
            if kind == "inlineStr":
                if shared_count is not None:
                    raise XlsxXmlError("XLSX mixed strings require no counters.")
                _shape(content, f"{{{_SHEET_NS}}}is")
                value = _text(_single(content))
                text_bytes += _text_length(value)
            elif kind == "s":
                _shape(content, f"{{{_SHEET_NS}}}v", text_leaf=True)
                index = _uint(content.text or "")
                if index >= len(shared):
                    raise XlsxXmlError("XLSX shared string index is out of range.")
                value = shared[index]
                text_bytes += lengths[index]
                used.add(index)
                references += 1
            else:
                raise XlsxXmlError("XLSX cells must use an approved string type.")
            if len(cells) >= _MAX_CELLS or text_bytes > _MAX_TEXT_BYTES:
                raise XlsxXmlError("XLSX cell projection exceeds the permitted limits.")
            cells.append((address, value))
            has_text = has_text or bool(value.strip())
    if len(used) != len(shared) or (
        shared_count is not None and references != shared_count
    ):
        raise XlsxXmlError("XLSX shared string usage does not match the table.")
    if not has_text:
        raise XlsxXmlError("XLSX has no non-whitespace cell text.")
    return cells


def read_xlsx_xml(parts: dict[str, bytes]) -> list[tuple[str, str]]:
    """Validate all XML parts and return ordered addresses and decoded strings."""
    _check_part_sizes(parts)
    shared_exists = _SHARED_STRINGS in parts
    types, budget = _parse_xml(parts[_CONTENT_TYPES], (_CT_NS,), _MAX_ELEMENTS)
    _check_content_types(types, shared_exists)
    root_rels, budget = _parse_xml(parts[_ROOT_RELS], (_REL_NS,), budget)
    _relationships(root_rels, {f"{_OFFICE_REL}/officeDocument": _WORKBOOK})
    workbook_rels, budget = _parse_xml(parts[_WORKBOOK_RELS], (_REL_NS,), budget)
    worksheet_kind = f"{_OFFICE_REL}/worksheet"
    targets = {worksheet_kind: "worksheets/sheet1.xml"}
    if shared_exists:
        targets[f"{_OFFICE_REL}/sharedStrings"] = "sharedStrings.xml"
    identifiers = _relationships(workbook_rels, targets)
    workbook, budget = _parse_xml(parts[_WORKBOOK], (_SHEET_NS, _OFFICE_REL), budget)
    _workbook(workbook, identifiers[worksheet_kind])
    shared: list[str] = []
    shared_count = None
    if shared_exists:
        strings, budget = _parse_xml(parts[_SHARED_STRINGS], (_SHEET_NS,), budget)
        shared, shared_count = _shared_strings(strings)
    worksheet, _ = _parse_xml(parts[_WORKSHEET], (_SHEET_NS,), budget)
    return _worksheet(worksheet, shared, shared_count)


def _control_parts() -> dict[str, bytes]:
    type_entries = []
    for tag, attributes in _TYPE_ENTRIES:
        xml_attrs = " ".join(f'{key}="{value}"' for key, value in attributes)
        type_entries.append(f"<{tag} {xml_attrs}/>")
    return {
        _CONTENT_TYPES: (
            f'{_XML_DECLARATION}<Types xmlns="{_CT_NS}">'
            f'{"".join(type_entries)}</Types>'
        ).encode(),
        _ROOT_RELS: (
            f'{_XML_DECLARATION}<Relationships xmlns="{_REL_NS}">'
            f'<Relationship Id="rId1" Type="{_OFFICE_REL}/officeDocument"'
            f' Target="{_WORKBOOK}"/></Relationships>'
        ).encode(),
        _WORKBOOK_RELS: (
            f'{_XML_DECLARATION}<Relationships xmlns="{_REL_NS}">'
            f'<Relationship Id="rId1" Type="{_OFFICE_REL}/worksheet"'
            ' Target="worksheets/sheet1.xml"/></Relationships>'
        ).encode(),
        _WORKBOOK: (
            f'{_XML_DECLARATION}<workbook xmlns="{_SHEET_NS}" xmlns:r="{_OFFICE_REL}">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
            '</workbook>'
        ).encode(),
    }


def write_xlsx_xml(cells: list[tuple[str, str]]) -> dict[str, bytes]:
    """Serialize fixed XML parts and inline strings from a validated projection."""
    validate_xlsx_cells(cells)
    parts = _control_parts()
    worksheet = bytearray(
        f'{_XML_DECLARATION}<worksheet xmlns="{_SHEET_NS}"><sheetData>', "utf-8"
    )
    closing = b"</sheetData></worksheet>"
    limit = _MAX_XML_BYTES - sum(map(len, parts.values())) - len(closing)
    for row, row_cells in groupby(cells, key=lambda item: _coordinate(item[0])[0]):
        worksheet.extend(f'<row r="{row}">'.encode())
        for address, value in row_cells:
            preserve = ' xml:space="preserve"' if value != value.strip() else ""
            markup = (
                f'<c r="{address}" t="inlineStr"><is>'
                f'<t{preserve}>{escape(value)}</t></is></c>'
            ).encode()
            if len(worksheet) + len(markup) + len(b"</row>") > limit:
                raise XlsxXmlError("XLSX XML exceeds the byte limit.")
            worksheet.extend(markup)
        worksheet.extend(b"</row>")
    worksheet.extend(closing)
    parts[_WORKSHEET] = bytes(worksheet)
    return parts
