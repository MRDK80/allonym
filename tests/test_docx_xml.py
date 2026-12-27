"""ADR-595 control XML and paragraph codec coverage with synthetic parts."""

from __future__ import annotations

import pytest

from allonym.docx_xml import (
    DocxXmlError,
    read_docx_xml,
    validate_docx_paragraphs,
    write_docx_xml,
)

_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_DOCUMENT = "word/document.xml"
_RELATIONSHIPS = "_rels/.rels"
_CONTENT_TYPES = "[Content_Types].xml"


def _with_body(body: str) -> dict[str, bytes]:
    parts = write_docx_xml(["placeholder"])
    parts[_DOCUMENT] = (
        f'<w:document xmlns:w="{_NS}"><w:body>{body}</w:body></w:document>'
    ).encode()
    return parts


def test_new_package_preserves_exact_utf8_paragraphs() -> None:
    paragraphs = ["RU: исходный текст & <>.", "", " EN: text ", "   ", "é\u0301"]
    parts = write_docx_xml(paragraphs)
    assert parts.keys() == {_CONTENT_TYPES, _RELATIONSHIPS, _DOCUMENT}
    assert read_docx_xml(parts) == paragraphs
    assert b"<w:p/>" in parts[_DOCUMENT]
    assert b'xml:space="preserve"> EN: text ' in parts[_DOCUMENT]
    assert b"&amp; &lt;&gt;" in parts[_DOCUMENT]
    assert write_docx_xml(paragraphs) == parts


def test_read_paragraph_concatenates_runs_and_adjacent_nodes() -> None:
    parts = _with_body(
        "<w:p> \n <w:r><w:t>Contact</w:t>"
        '<w:t xml:space="preserve"> </w:t><w:t>case</w:t></w:r>'
        "<w:r><w:t>@example.test</w:t></w:r></w:p>"
        "<w:p/>"
    )
    assert read_docx_xml(parts) == ["Contact case@example.test", ""]


@pytest.mark.parametrize(
    "body",
    [
        '<w:p><w:r><w:t> leading</w:t></w:r></w:p>',
        '<w:p><w:r><w:t>trailing&#x20;</w:t></w:r></w:p>',
        '<w:p><w:r><w:t xml:space="default">text</w:t></w:r></w:p>',
        '<w:p><w:r><w:t mode="test">text</w:t></w:r></w:p>',
        '<w:p prop="extra"><w:r><w:t>text</w:t></w:r></w:p>',
        '<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>text</w:t></w:r></w:p>',
        '<w:p><w:r><w:instrText>ordinary sample</w:instrText></w:r></w:p>',
        '<w:p><w:r><w:t>text</w:t><w:br/></w:r></w:p>',
        '<w:p><w:r><w:t>text</w:t><w:tab/></w:r></w:p>',
        '<w:p><w:r><w:t>text</w:t></w:r><w:ins/></w:p>',
        '<w:p><w:r><w:t>text</w:t></w:r><w:r/></w:p>',
        '<w:p><w:r><w:t>text<w:r/></w:t></w:r></w:p>',
        '<w:p><w:r><w:t>text</w:t>non-element text</w:r></w:p>',
        '<w:p><w:r><w:t>text</w:t></w:r>\u00a0</w:p>',
        '<w:p><w:r><w:t>text</w:t></w:r></w:p><w:tbl/>',
        '<w:p><w:r><w:t>text</w:t></w:r></w:p><w:sectPr/>',
        '<w:p><w:r><w:t>embedded&#9;tab</w:t></w:r></w:p>',
        '<w:p><w:r><w:t>embedded&#13;break</w:t></w:r></w:p>',
        '<w:p><w:r><w:t>embedded\u2028break</w:t></w:r></w:p>',
        '<w:p><w:r><w:t>embedded\u200bcontrol</w:t></w:r></w:p>',
        '<w:p><w:r><w:t>text</w:t></w:r></w:p><!-- comment -->',
        '<w:p><w:r><w:t>text</w:t></w:r></w:p><?sample metadata?>',
        '<w:p><w:r><w:t><![CDATA[sample]]></w:t></w:r></w:p>',
        '<w:p><w:r><w:t>&unknown;</w:t></w:r></w:p>',
        '<w:p xmlns:x="urn:other"><w:r><w:t>text</w:t></w:r></w:p>',
        '<w:p/>',
    ],
)
def test_read_refuses_unapproved_body_syntax(body: str) -> None:
    with pytest.raises(DocxXmlError):
        read_docx_xml(_with_body(body))


def test_xml_lexical_controls_and_utf8() -> None:
    parts = write_docx_xml(["sample"])
    document = parts[_DOCUMENT]
    for mutated in (
        document.replace(b"?>", b"?><!DOCTYPE w:document>", 1),
        document.replace(b"UTF-8", b"ISO-8859-1", 1),
        document.replace(b"1.0", b"1.1", 1),
        document.replace(b"sample", b"\xff", 1),
        document.decode().encode("utf-16"),
    ):
        with pytest.raises(DocxXmlError):
            read_docx_xml({**parts, _DOCUMENT: mutated})


def test_control_part_inventory_and_content_types() -> None:
    parts = write_docx_xml(["sample"])
    types = parts[_CONTENT_TYPES]
    for mutated in (
        types.replace(b'application/xml', b'text/plain'),
        types.replace(b"/word/document.xml", b"/word/other.xml"),
        types.replace(b'Extension="xml"', b'Extension="rels"'),
        types.replace(b"</Types>", b"<Default/></Types>"),
    ):
        with pytest.raises(DocxXmlError):
            read_docx_xml({**parts, _CONTENT_TYPES: mutated})
    with pytest.raises(DocxXmlError):
        read_docx_xml({**parts, "docProps/core.xml": b"<meta/>"})
    with pytest.raises(DocxXmlError):
        read_docx_xml({name: part for name, part in parts.items() if name != _DOCUMENT})


def test_control_relationships_accept_only_the_main_internal_target() -> None:
    parts = write_docx_xml(["sample"])
    relationships = parts[_RELATIONSHIPS]
    internal = relationships.replace(b'Target=', b'TargetMode="Internal" Target=')
    assert read_docx_xml({**parts, _RELATIONSHIPS: internal}) == ["sample"]
    for mutated in (
        relationships.replace(b'Target=', b'TargetMode="External" Target='),
        relationships.replace(b'word/document.xml', b'/word/document.xml'),
        relationships.replace(b'word/document.xml', b'word/other.xml'),
        relationships.replace(b'Id="rId1"', b'Id="1rId"'),
        relationships.replace(b'Id="rId1"', b'Id="' + b"r" * 33 + b'"'),
        relationships.replace(b"</Relationships>", b"<Relationship/></Relationships>"),
    ):
        with pytest.raises(DocxXmlError):
            read_docx_xml({**parts, _RELATIONSHIPS: mutated})


@pytest.mark.parametrize(
    "paragraphs",
    [
        [],
        [" ", " "],
        ["x" * 16_385],
        ["x"] * 2_001,
        ["я" * 16_384] * 16,
        ["embedded\nnewline"],
        ["embedded\ttab"],
        ["embedded\u200dformat"],
        ["invalid\ud800xml"],
        ["\uffff"],
    ],
)
def test_writer_uses_same_paragraph_policy(paragraphs: list[str]) -> None:
    with pytest.raises(DocxXmlError):
        validate_docx_paragraphs(paragraphs)
    with pytest.raises(DocxXmlError):
        write_docx_xml(paragraphs)


def test_xml_budget_counts_generated_and_read_xml() -> None:
    parts = write_docx_xml(["sample"])
    with pytest.raises(DocxXmlError):
        read_docx_xml({**parts, _RELATIONSHIPS: b" " * 16_385})
    with pytest.raises(DocxXmlError):
        read_docx_xml({**parts, _DOCUMENT: b" " * (2 * 1024 * 1024)})
    with pytest.raises(DocxXmlError):
        write_docx_xml(["&" * 16_000] * 32)
    assert read_docx_xml(write_docx_xml(["x" * 16_384])) == ["x" * 16_384]


def test_parse_budgets_fragments_elements_and_depth() -> None:
    with pytest.raises(DocxXmlError):
        read_docx_xml(_with_body("<w:p><w:r>" + "<w:t/>" * 16_001 + "</w:r></w:p>"))
    with pytest.raises(DocxXmlError):
        read_docx_xml(_with_body("<w:p/>" * 40_001))
    deep = "<w:p>" * 9 + "</w:p>" * 9
    with pytest.raises(DocxXmlError):
        read_docx_xml(_with_body(deep))
