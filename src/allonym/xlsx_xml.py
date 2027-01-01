"""Strict, bounded SpreadsheetML XML and cell projection for ADR-599 and ADR-723."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from itertools import groupby
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape

from allonym.json_document import DocumentError
from allonym.tabular_document import check_cell
from allonym.xlsx_package import MAX_XLSX_SHEETS, XLSX_SHEET_PARTS

_CONTENT_TYPES = "[Content_Types].xml"
_ROOT_RELS = "_rels/.rels"
_WORKBOOK = "xl/workbook.xml"
_WORKBOOK_RELS = "xl/_rels/workbook.xml.rels"
_SHARED_STRINGS = "xl/sharedStrings.xml"
_CONTROL_PARTS = {_CONTENT_TYPES, _ROOT_RELS, _WORKBOOK, _WORKBOOK_RELS}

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
_BASE_TYPE_ENTRIES = (
    ("Default", (("Extension", "rels"), ("ContentType", _REL_MEDIA))),
    ("Default", (("Extension", "xml"), ("ContentType", "application/xml"))),
    ("Override", (("PartName", f"/{_WORKBOOK}"),
                  ("ContentType", f"{_SHEET_MEDIA}.sheet.main+xml"))),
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


def _sheet_parts(parts: dict[str, bytes]) -> tuple[str, ...]:
    worksheets = parts.keys() - _CONTROL_PARTS - {_SHARED_STRINGS}
    ordered = XLSX_SHEET_PARTS[:len(worksheets)]
    if not ordered or worksheets != set(ordered) or not _CONTROL_PARTS <= parts.keys():
        raise XlsxXmlError("XLSX XML has unexpected parts.")
    if (
        any(len(parts[name]) > _MAX_CONTROL_BYTES for name in _CONTROL_PARTS)
        or sum(map(len, parts.values())) > _MAX_XML_BYTES
    ):
        raise XlsxXmlError("XLSX XML exceeds the byte limit.")
    return ordered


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


def _type_entries(
    sheets: tuple[str, ...],
) -> tuple[tuple[str, tuple[tuple[str, str], ...]], ...]:
    return (*_BASE_TYPE_ENTRIES, *(
        ("Override", (("PartName", f"/{path}"),
                      ("ContentType", f"{_SHEET_MEDIA}.worksheet+xml")))
        for path in sheets
    ))


def _check_content_types(
    root: ET.Element, sheets: tuple[str, ...], shared: bool,
) -> None:
    _shape(root, f"{{{_CT_NS}}}Types")
    expected = _type_entries(sheets)
    if shared:
        expected = (*expected, _SHARED_TYPE)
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


def _relationships(
    root: ET.Element, expected: set[tuple[str, str]],
) -> dict[tuple[str, str], str]:
    _shape(root, f"{{{_REL_NS}}}Relationships")
    identifiers: dict[tuple[str, str], str] = {}
    seen_ids: set[str] = set()
    for element in root:
        attrs = dict(element.attrib)
        mode = attrs.pop("TargetMode", "Internal")
        identifier = attrs.pop("Id", "")
        kind = attrs.pop("Type", "")
        relationship = (kind, attrs.pop("Target", ""))
        if (
            element.tag != f"{{{_REL_NS}}}Relationship"
            or len(element)
            or not _structural_space(element.text)
            or not _structural_space(element.tail)
            or attrs
            or mode != "Internal"
            or not _REL_ID.fullmatch(identifier)
            or identifier in seen_ids
            or relationship not in expected
            or relationship in identifiers
        ):
            raise XlsxXmlError("XLSX contains an unsupported relationship.")
        identifiers[relationship] = identifier
        seen_ids.add(identifier)
    if identifiers.keys() != expected:
        raise XlsxXmlError("XLSX relationships are incomplete.")
    return identifiers


def _workbook(root: ET.Element, worksheet_ids: list[str]) -> None:
    _shape(root, f"{{{_SHEET_NS}}}workbook")
    sheets = _single(root)
    _shape(sheets, f"{{{_SHEET_NS}}}sheets")
    if len(sheets) != len(worksheet_ids):
        raise XlsxXmlError("XLSX sheet inventory does not match the workbook.")
    for i, (sheet, identifier) in enumerate(zip(sheets, worksheet_ids, strict=True), 1):
        attrs = {
            "name": f"Sheet{i}", "sheetId": str(i), f"{{{_OFFICE_REL}}}id": identifier,
        }
        if "state" in sheet.attrib:
            attrs["state"] = "visible"
        _shape(sheet, f"{{{_SHEET_NS}}}sheet", set(attrs))
        if len(sheet) or sheet.attrib != attrs:
            raise XlsxXmlError("XLSX requires visible sheets in canonical order.")


def split_xlsx_position(position: str) -> tuple[int, str]:
    """Return sheet ordinal (zero for the original profile) and A1 address."""
    title, separator, address = position.partition("!")
    if not separator:
        return 0, position
    if (
        len(title) != 6 or not title.startswith("Sheet")
        or not "1" <= title[-1] <= str(MAX_XLSX_SHEETS)
    ):
        raise XlsxXmlError("XLSX contains an invalid sheet ordinal.")
    return int(title[-1]), address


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
    sheet, _ = split_xlsx_position(cells[0][0])
    multiple = sheet != 0
    if multiple and sheet != 1:
        raise XlsxXmlError("XLSX sheets must start at Sheet1.")
    previous = (0, 0)
    text_bytes = 0
    has_text = False
    for position, value in cells:
        ordinal, address = split_xlsx_position(position)
        if ordinal != sheet:
            if not multiple or ordinal != sheet + 1:
                raise XlsxXmlError("XLSX sheets must be consecutive and ordered.")
            sheet = ordinal
            previous = (0, 0)
        coordinate = _coordinate(address)
        if coordinate <= previous:
            raise XlsxXmlError("XLSX cell addresses must be strictly ordered.")
        previous = coordinate
        text_bytes += _text_length(value)
        if text_bytes > _MAX_TEXT_BYTES:
            raise XlsxXmlError("XLSX text exceeds the byte limit.")
        has_text = has_text or bool(value.strip())
    if multiple and sheet == 1:
        raise XlsxXmlError("XLSX requires at least two sheets in this projection.")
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


@dataclass
class _WorkbookCells:
    shared: list[str]
    shared_count: int | None
    lengths: list[int]
    used: set[int] = field(default_factory=set)
    references: int = 0
    text_bytes: int = 0
    values: list[tuple[str, str]] = field(default_factory=list)


def _worksheet(root: ET.Element, cells: _WorkbookCells, prefix: str) -> None:
    _shape(root, f"{{{_SHEET_NS}}}worksheet")
    data = _single(root)
    _shape(data, f"{{{_SHEET_NS}}}sheetData")
    if not len(data):
        raise XlsxXmlError("XLSX worksheet requires at least one explicit cell.")
    previous_row = 0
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
                if cells.shared_count is not None:
                    raise XlsxXmlError("XLSX mixed strings require no counters.")
                _shape(content, f"{{{_SHEET_NS}}}is")
                value = _text(_single(content))
                cells.text_bytes += _text_length(value)
            elif kind == "s":
                _shape(content, f"{{{_SHEET_NS}}}v", text_leaf=True)
                index = _uint(content.text or "")
                if index >= len(cells.shared):
                    raise XlsxXmlError("XLSX shared string index is out of range.")
                value = cells.shared[index]
                cells.text_bytes += cells.lengths[index]
                cells.used.add(index)
                cells.references += 1
            else:
                raise XlsxXmlError("XLSX cells must use an approved string type.")
            if len(cells.values) >= _MAX_CELLS or cells.text_bytes > _MAX_TEXT_BYTES:
                raise XlsxXmlError("XLSX cell projection exceeds the permitted limits.")
            cells.values.append((prefix + address, value))


def read_xlsx_xml(parts: dict[str, bytes]) -> list[tuple[str, str]]:
    """Validate the entire workbook and return ordered cell identities and strings."""
    sheets = _sheet_parts(parts)
    shared_exists = _SHARED_STRINGS in parts
    types, budget = _parse_xml(parts[_CONTENT_TYPES], (_CT_NS,), _MAX_ELEMENTS)
    _check_content_types(types, sheets, shared_exists)
    root_rels, budget = _parse_xml(parts[_ROOT_RELS], (_REL_NS,), budget)
    _relationships(root_rels, {(f"{_OFFICE_REL}/officeDocument", _WORKBOOK)})
    workbook_rels, budget = _parse_xml(parts[_WORKBOOK_RELS], (_REL_NS,), budget)
    sheet_links = [
        (f"{_OFFICE_REL}/worksheet", path.removeprefix("xl/")) for path in sheets
    ]
    targets = set(sheet_links)
    if shared_exists:
        targets.add((f"{_OFFICE_REL}/sharedStrings", "sharedStrings.xml"))
    identifiers = _relationships(workbook_rels, targets)
    workbook, budget = _parse_xml(parts[_WORKBOOK], (_SHEET_NS, _OFFICE_REL), budget)
    _workbook(workbook, [identifiers[link] for link in sheet_links])
    shared: list[str] = []
    shared_count = None
    if shared_exists:
        strings, budget = _parse_xml(parts[_SHARED_STRINGS], (_SHEET_NS,), budget)
        shared, shared_count = _shared_strings(strings)
    lengths = [_text_length(value) for value in shared]
    cells = _WorkbookCells(shared, shared_count, lengths)
    for i, path in enumerate(sheets, 1):
        worksheet, budget = _parse_xml(parts[path], (_SHEET_NS,), budget)
        _worksheet(worksheet, cells, f"Sheet{i}!" if len(sheets) > 1 else "")
    if len(cells.used) != len(shared) or (
        shared_count is not None and cells.references != shared_count
    ):
        raise XlsxXmlError("XLSX shared string usage does not match the table.")
    if not any(value.strip() for _, value in cells.values):
        raise XlsxXmlError("XLSX has no non-whitespace cell text.")
    return cells.values


def _control_parts(sheets: tuple[str, ...]) -> dict[str, bytes]:
    type_entries = []
    for tag, attributes in _type_entries(sheets):
        xml_attrs = " ".join(f'{key}="{value}"' for key, value in attributes)
        type_entries.append(f"<{tag} {xml_attrs}/>")
    relationships = []
    sheet_entries = []
    for i, path in enumerate(sheets, 1):
        target = path.removeprefix("xl/")
        relationships.append(
            f'<Relationship Id="rId{i}" Type="{_OFFICE_REL}/worksheet"'
            f' Target="{target}"/>'
        )
        sheet_entries.append(f'<sheet name="Sheet{i}" sheetId="{i}" r:id="rId{i}"/>')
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
            f'{"".join(relationships)}</Relationships>'
        ).encode(),
        _WORKBOOK: (
            f'{_XML_DECLARATION}<workbook xmlns="{_SHEET_NS}" xmlns:r="{_OFFICE_REL}">'
            f'<sheets>{"".join(sheet_entries)}</sheets></workbook>'
        ).encode(),
    }


def _write_sheet(cells: list[tuple[str, str]], limit: int) -> bytes:
    worksheet = bytearray(
        f'{_XML_DECLARATION}<worksheet xmlns="{_SHEET_NS}"><sheetData>', "utf-8"
    )
    closing = b"</sheetData></worksheet>"
    for row, row_cells in groupby(cells, key=lambda item: _coordinate(item[0])[0]):
        worksheet.extend(f'<row r="{row}">'.encode())
        for address, value in row_cells:
            preserve = ' xml:space="preserve"' if value != value.strip() else ""
            markup = (
                f'<c r="{address}" t="inlineStr"><is>'
                f'<t{preserve}>{escape(value)}</t></is></c>'
            ).encode()
            if len(worksheet) + len(markup) + len(b"</row>") + len(closing) > limit:
                raise XlsxXmlError("XLSX XML exceeds the byte limit.")
            worksheet.extend(markup)
        worksheet.extend(b"</row>")
    worksheet.extend(closing)
    return bytes(worksheet)


def write_xlsx_xml(cells: list[tuple[str, str]]) -> dict[str, bytes]:
    """Serialize fixed XML parts and inline strings from a validated projection."""
    validate_xlsx_cells(cells)
    sheet_count = split_xlsx_position(cells[-1][0])[0] or 1
    sheets = XLSX_SHEET_PARTS[:sheet_count]
    parts = _control_parts(sheets)
    remaining = _MAX_XML_BYTES - sum(map(len, parts.values()))
    by_sheet = groupby(cells, key=lambda item: split_xlsx_position(item[0])[0])
    for path, (_, items) in zip(sheets, by_sheet, strict=True):
        values = [
            (split_xlsx_position(position)[1], value) for position, value in items
        ]
        parts[path] = _write_sheet(values, remaining)
        remaining -= len(parts[path])
    return parts
