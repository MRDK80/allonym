"""Bounded OOXML control parts, paragraphs and tables for ADR-595 and ADR-722."""

from __future__ import annotations

import re
import unicodedata
from xml.etree import ElementTree as ET
from xml.parsers import expat
from xml.sax.saxutils import escape

_CONTENT_TYPES = "[Content_Types].xml"
_RELATIONSHIPS = "_rels/.rels"
_DOCUMENT = "word/document.xml"
_PARTS = {_CONTENT_TYPES, _RELATIONSHIPS, _DOCUMENT}
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_XML_SPACE = f"{{{_XML_NS}}}space"
_DOCUMENT_REL = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    "/officeDocument"
)
_DOCUMENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml"
    ".document.main+xml"
)
_REL_TYPE = "application/vnd.openxmlformats-package.relationships+xml"
_REL_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,31}")
_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'
_XML_WHITESPACE = " \t\r\n"
_MAX_XML_BYTES = 2 * 1024 * 1024
_MAX_CONTROL_BYTES = 16 * 1024
_MAX_TEXT_BYTES = 512 * 1024
_MAX_PARAGRAPHS = 2_000
_MAX_COLUMNS = 64
_MAX_FRAGMENTS = 16_000
_MAX_ELEMENTS = 40_000
_MAX_DEPTH = 8
_MAX_PARAGRAPH_LENGTH = 16_384

_TYPE_ENTRIES = (
    ("Default", (("ContentType", _REL_TYPE), ("Extension", "rels"))),
    ("Default", (("ContentType", "application/xml"), ("Extension", "xml"))),
    ("Override", (("ContentType", _DOCUMENT_TYPE), ("PartName", f"/{_DOCUMENT}"))),
)


# Empty for 2.5. Otherwise one entry per body block, in reading order.
DocxLayout = tuple[tuple[int, int] | None, ...]


class DocxXmlError(ValueError):
    """The DOCX XML is outside the profile; messages never contain input data."""


def _check_part_sizes(parts: dict[str, bytes]) -> None:
    if parts.keys() != _PARTS:
        raise DocxXmlError("DOCX XML requires exactly three approved parts.")
    if (
        len(parts[_CONTENT_TYPES]) > _MAX_CONTROL_BYTES
        or len(parts[_RELATIONSHIPS]) > _MAX_CONTROL_BYTES
        or sum(map(len, parts.values())) > _MAX_XML_BYTES
    ):
        raise DocxXmlError("DOCX XML exceeds the byte limit.")


def _xml_name(name: str) -> str:
    return "{" + name if "}" in name else name


def _reject_markup(*args: object) -> None:
    raise DocxXmlError("DOCX XML contains unsupported markup.")


def _parse_xml(data: bytes, namespace: str, budget: int) -> tuple[ET.Element, int]:
    builder = ET.TreeBuilder()
    parser = expat.ParserCreate("UTF-8", "}")
    depth = 0

    def start(name: str, attributes: dict[str, str]) -> None:
        nonlocal depth, budget
        depth += 1
        budget -= 1
        if budget < 0 or depth > _MAX_DEPTH:
            raise DocxXmlError("DOCX XML exceeds the element or depth limit.")
        builder.start(_xml_name(name), {_xml_name(k): v for k, v in attributes.items()})

    def end(name: str) -> None:
        nonlocal depth
        builder.end(_xml_name(name))
        depth -= 1

    def declaration(version: str, encoding: str | None, standalone: int) -> None:
        if version != "1.0" or (encoding is not None and encoding.lower() != "utf-8"):
            raise DocxXmlError("DOCX requires UTF-8 XML 1.0.")

    def namespace_declaration(prefix: str | None, uri: str | None) -> None:
        if uri != namespace and (prefix, uri) != ("xml", _XML_NS):
            raise DocxXmlError("DOCX XML contains an unsupported namespace.")

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = builder.data
    parser.XmlDeclHandler = declaration
    parser.StartNamespaceDeclHandler = namespace_declaration
    parser.StartDoctypeDeclHandler = _reject_markup
    parser.ProcessingInstructionHandler = _reject_markup
    parser.CommentHandler = _reject_markup
    parser.StartCdataSectionHandler = _reject_markup
    # A complete bounded byte string avoids reparsing a long partial token on
    # older Expat versions. DOCTYPE is rejected before any entity is defined.
    if b"\0" in data:
        raise DocxXmlError("DOCX requires UTF-8 XML 1.0.")
    try:
        parser.Parse(data, True)
    except expat.ExpatError:
        raise DocxXmlError("Invalid DOCX XML.") from None
    return builder.close(), budget


def _structural_space(text: str | None) -> bool:
    return not (text or "").strip(_XML_WHITESPACE)


def _container(element: ET.Element, tag: str) -> None:
    if (
        element.tag != tag
        or element.attrib
        or not _structural_space(element.text)
        or not _structural_space(element.tail)
    ):
        raise DocxXmlError("DOCX XML contains unexpected structure or attributes.")


def _control_leaf(element: ET.Element) -> None:
    if len(element) or not _structural_space(element.text):
        raise DocxXmlError("DOCX control XML contains unexpected content.")
    if not _structural_space(element.tail):
        raise DocxXmlError("DOCX control XML contains unexpected content.")


def _check_content_types(root: ET.Element) -> None:
    _container(root, f"{{{_CT_NS}}}Types")
    entries = {
        (f"{{{_CT_NS}}}{name}", attributes) for name, attributes in _TYPE_ENTRIES
    }
    if len(root) != len(entries):
        raise DocxXmlError("DOCX must declare only approved content types.")
    for child in root:
        _control_leaf(child)
        entry = (child.tag, tuple(sorted(child.attrib.items())))
        if entry not in entries:
            raise DocxXmlError("DOCX must declare only approved content types.")
        entries.remove(entry)


def _check_relationships(root: ET.Element) -> None:
    _container(root, f"{{{_REL_NS}}}Relationships")
    if len(root) != 1 or root[0].tag != f"{{{_REL_NS}}}Relationship":
        raise DocxXmlError("DOCX requires one internal document relationship.")
    relationship = root[0]
    _control_leaf(relationship)
    attributes = dict(relationship.attrib)
    identifier = attributes.pop("Id", "")
    mode = attributes.pop("TargetMode", "Internal")
    if (
        not _REL_ID.fullmatch(identifier)
        or mode != "Internal"
        or attributes != {"Type": _DOCUMENT_REL, "Target": _DOCUMENT}
    ):
        raise DocxXmlError("DOCX requires one internal document relationship.")


def _check_paragraph_text(paragraph: str) -> int:
    if len(paragraph) > _MAX_PARAGRAPH_LENGTH:
        raise DocxXmlError("DOCX paragraph exceeds the length limit.")
    if any(
        unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        or char in "\ufffe\uffff"
        for char in paragraph
    ):
        raise DocxXmlError("DOCX text contains unsupported characters.")
    return len(paragraph.encode("utf-8"))


def validate_docx_paragraphs(paragraphs: list[str]) -> None:
    """Check the paragraph projection before protection or XML serialization."""
    if not 1 <= len(paragraphs) <= _MAX_PARAGRAPHS:
        raise DocxXmlError("DOCX has an unsupported paragraph count.")
    text_bytes = len(paragraphs) - 1
    has_text = False
    for paragraph in paragraphs:
        text_bytes += _check_paragraph_text(paragraph)
        if text_bytes > _MAX_TEXT_BYTES:
            raise DocxXmlError("DOCX paragraph projection exceeds the byte limit.")
        has_text = has_text or bool(paragraph.strip())
    if not has_text:
        raise DocxXmlError("DOCX has no non-whitespace paragraph text.")


def _read_text(element: ET.Element) -> str:
    if element.tag != f"{{{_WORD_NS}}}t" or len(element):
        raise DocxXmlError("DOCX run contains unsupported elements.")
    preserve = element.attrib == {_XML_SPACE: "preserve"}
    if (element.attrib and not preserve) or not _structural_space(element.tail):
        raise DocxXmlError("DOCX text contains unsupported attributes or structure.")
    text = element.text or ""
    if not preserve and text != text.strip():
        raise DocxXmlError("DOCX edge whitespace requires explicit preservation.")
    return text


def _layout_size(layout: DocxLayout) -> int:
    if not 1 <= len(layout) <= _MAX_PARAGRAPHS:
        raise DocxXmlError("Invalid DOCX block count.")
    count = 0
    has_table = False
    for block in layout:
        if block is None:
            count += 1
        else:
            rows, columns = block
            if (
                type(rows) is not int or type(columns) is not int
                or not 1 <= rows <= _MAX_PARAGRAPHS or not 1 <= columns <= _MAX_COLUMNS
            ):
                raise DocxXmlError("Invalid DOCX table dimensions.")
            has_table = True
            count += rows * columns
        if count > _MAX_PARAGRAPHS:
            raise DocxXmlError("DOCX exceeds the combined paragraph count.")
    if not has_table:
        raise DocxXmlError("DOCX table layout requires a table.")
    return count


def read_docx_layout(raw: object, line_count: int) -> DocxLayout:
    """Check the signed 2.7 shape without expanding any untrusted dimensions."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= _MAX_PARAGRAPHS:
        raise DocxXmlError("Invalid DOCX layout.")
    blocks: list[tuple[int, int] | None] = []
    for item in raw:
        if item == "p":
            blocks.append(None)
        elif isinstance(item, list) and len(item) == 2:
            blocks.append((item[0], item[1]))
        else:
            raise DocxXmlError("Invalid DOCX layout block.")
    layout = tuple(blocks)
    if _layout_size(layout) != line_count:
        raise DocxXmlError("DOCX layout does not match the protected lines.")
    return layout


def _table_paragraphs(
    table: ET.Element, remaining: int,
) -> tuple[tuple[int, int], list[ET.Element]]:
    _container(table, f"{{{_WORD_NS}}}tbl")
    rows = list(table)
    grid = None
    if rows and rows[0].tag == f"{{{_WORD_NS}}}tblGrid":
        grid = rows.pop(0)
        _container(grid, f"{{{_WORD_NS}}}tblGrid")
    if not rows or not 1 <= len(rows[0]) <= _MAX_COLUMNS:
        raise DocxXmlError("Invalid DOCX table size.")
    width = len(rows[0])
    if len(rows) * width > remaining:
        raise DocxXmlError("DOCX exceeds the combined paragraph count.")
    if grid is not None:
        if len(grid) != width:
            raise DocxXmlError("DOCX grid width mismatch.")
        for column in grid:
            _container(column, f"{{{_WORD_NS}}}gridCol")
            _control_leaf(column)
    paragraphs = []
    for row in rows:
        _container(row, f"{{{_WORD_NS}}}tr")
        if len(row) != width:
            raise DocxXmlError("DOCX table must be rectangular.")
        for cell in row:
            _container(cell, f"{{{_WORD_NS}}}tc")
            if len(cell) != 1:
                raise DocxXmlError("DOCX cells require one paragraph.")
            paragraphs.append(cell[0])
    return (len(rows), width), paragraphs


def _read_body(root: ET.Element) -> tuple[list[str], DocxLayout]:
    _container(root, f"{{{_WORD_NS}}}document")
    if len(root) != 1:
        raise DocxXmlError("DOCX requires a single main body.")
    body = root[0]
    _container(body, f"{{{_WORD_NS}}}body")
    if not 1 <= len(body) <= _MAX_PARAGRAPHS:
        raise DocxXmlError("DOCX has an unsupported paragraph count.")
    blocks: list[tuple[int, int] | None] = []
    elements: list[ET.Element] = []
    for block in body:
        if block.tag == f"{{{_WORD_NS}}}tbl":
            shape, cells = _table_paragraphs(block, _MAX_PARAGRAPHS - len(elements))
            blocks.append(shape)
            elements.extend(cells)
        else:
            if len(elements) == _MAX_PARAGRAPHS:
                raise DocxXmlError("DOCX exceeds the combined paragraph count.")
            blocks.append(None)
            elements.append(block)
    remaining = _MAX_FRAGMENTS
    paragraphs = []
    for paragraph in elements:
        _container(paragraph, f"{{{_WORD_NS}}}p")
        pieces = []
        length = 0
        for run in paragraph:
            _container(run, f"{{{_WORD_NS}}}r")
            if not len(run):
                raise DocxXmlError("DOCX run has no text element.")
            remaining -= len(run)
            if remaining < 0:
                raise DocxXmlError("DOCX exceeds the text fragment limit.")
            for element in run:
                text = _read_text(element)
                length += len(text)
                if length > _MAX_PARAGRAPH_LENGTH:
                    raise DocxXmlError("DOCX paragraph exceeds the length limit.")
                pieces.append(text)
        paragraphs.append("".join(pieces))
    validate_docx_paragraphs(paragraphs)
    return paragraphs, tuple(blocks) if any(blocks) else ()


def read_docx_blocks(parts: dict[str, bytes]) -> tuple[list[str], DocxLayout]:
    """Validate all three XML parts and return their exact paragraph values."""
    _check_part_sizes(parts)
    types, budget = _parse_xml(parts[_CONTENT_TYPES], _CT_NS, _MAX_ELEMENTS)
    _check_content_types(types)
    relationships, budget = _parse_xml(parts[_RELATIONSHIPS], _REL_NS, budget)
    _check_relationships(relationships)
    document, _ = _parse_xml(parts[_DOCUMENT], _WORD_NS, budget)
    return _read_body(document)


def read_docx_xml(parts: dict[str, bytes]) -> list[str]:
    """Read the plain paragraph profile without silently flattening a table."""
    paragraphs, layout = read_docx_blocks(parts)
    if layout:
        raise DocxXmlError("DOCX tables require layout-aware processing.")
    return paragraphs


def _paragraph_markup(paragraph: str) -> str:
    if not paragraph:
        return "<w:p/>"
    preserve = ' xml:space="preserve"' if paragraph != paragraph.strip() else ""
    return f"<w:p><w:r><w:t{preserve}>{escape(paragraph)}</w:t></w:r></w:p>"


def write_docx_xml(
    paragraphs: list[str], layout: DocxLayout = (),
) -> dict[str, bytes]:
    """Build fresh fixed control parts and canonical XML from paragraphs."""
    validate_docx_paragraphs(paragraphs)
    type_entries = []
    for name, attributes in _TYPE_ENTRIES:
        xml_attributes = " ".join(f'{key}="{value}"' for key, value in attributes)
        type_entries.append(f"<{name} {xml_attributes}/>")
    types = f'{_XML_DECLARATION}<Types xmlns="{_CT_NS}">{"".join(type_entries)}</Types>'
    relationships = (
        f'{_XML_DECLARATION}<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_DOCUMENT_REL}" Target="{_DOCUMENT}"/>'
        '</Relationships>'
    )
    parts = {
        _CONTENT_TYPES: types.encode("utf-8"),
        _RELATIONSHIPS: relationships.encode("utf-8"),
    }
    opening = f'{_XML_DECLARATION}<w:document xmlns:w="{_WORD_NS}"><w:body>'
    closing = b"</w:body></w:document>"
    body = bytearray(opening, "utf-8")
    limit = _MAX_XML_BYTES - sum(map(len, parts.values())) - len(closing)
    if layout and _layout_size(layout) != len(paragraphs):
        raise DocxXmlError("DOCX layout does not match the paragraph count.")

    def append(markup: str) -> None:
        encoded = markup.encode("utf-8")
        if len(body) + len(encoded) > limit:
            raise DocxXmlError("DOCX XML exceeds the byte limit.")
        body.extend(encoded)

    values = iter(paragraphs)
    for block in layout or (None,) * len(paragraphs):
        if block is None:
            append(_paragraph_markup(next(values)))
            continue
        rows, columns = block
        append("<w:tbl><w:tblGrid>" + "<w:gridCol/>" * columns + "</w:tblGrid>")
        for _ in range(rows):
            append("<w:tr>")
            for _ in range(columns):
                append("<w:tc>" + _paragraph_markup(next(values)) + "</w:tc>")
            append("</w:tr>")
        append("</w:tbl>")
    body.extend(closing)
    parts[_DOCUMENT] = bytes(body)
    return parts
