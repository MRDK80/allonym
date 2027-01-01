"""Synthetic #721 baseline. Expected facts never come from the reader under test."""

from __future__ import annotations

import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from allonym import (
    DetectionError,
    GatewayConfig,
    ImageOCRConfig,
    ImageReview,
    PdfReview,
    PreparedPayload,
    PrivacyGateway,
)
from allonym.docx_document import read_docx_text
from allonym.docx_xml import write_docx_xml
from allonym.pdf_profile import _page_bytes
from allonym.xlsx_document import read_xlsx_projection
from allonym.xlsx_xml import write_xlsx_xml
from tests.pdf598_fixture import FIXED_FONT, encode_lines, make_digital_pdf
from tests.pdf620_fixture import make_scan_pdf


@pytest.fixture
def gateway(
    tmp_path: Path,
    signing_profile: Path,
    fernet_key: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> PrivacyGateway:
    monkeypatch.setattr("allonym.keystore.get_key", lambda: fernet_key)
    monkeypatch.setattr("allonym.restore.get_all_keys", lambda: [fernet_key])
    return PrivacyGateway(
        GatewayConfig(
            signing_profile_dir=signing_profile,
            workspace_dir=tmp_path / "work",
        )
    )


def _package(parts: dict[str, bytes]) -> bytes:
    # Keep unsupported XML intact, including extra parts the product writer rejects.
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name, value in parts.items():
            archive.writestr(name, value)
    return data.getvalue()


def _docx(extra: str = "") -> dict[str, bytes]:
    parts = write_docx_xml(["Заявка", "", "To: case@example.test"])
    name = "word/document.xml"
    parts[name] = (
        parts[name]
        .replace(b"case@example.test", b"case@</w:t></w:r><w:r><w:t>example.test")
        .replace(b"</w:body>", extra.encode() + b"</w:body>")
    )
    assert b"case@</w:t>" in parts[name]
    return parts


def _xlsx() -> dict[str, bytes]:
    return write_xlsx_xml(
        [("A1", "Заявка"), ("C1", ""), ("A3", "00123"), ("B3", "case@example.test")]
    )


@pytest.mark.parametrize("with_table", [False, True], ids=["letter", "price-table"])
def test_letter_split_across_runs(
    gateway: PrivacyGateway, tmp_path: Path, with_table: bool,
) -> None:
    # ADR-722 moves the original #721 one-cell price table into the accepted set.
    table = (
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>42</w:t></w:r>"
        "</w:p></w:tc></w:tr></w:tbl>"
    )
    suffix = "\n42" if with_table else ""
    source = tmp_path / "letter.docx"
    source.write_bytes(_package(_docx(table if with_table else "")))
    expected = "Заявка\n\nTo: case@example.test" + suffix
    assert read_docx_text(source) == expected
    local = tmp_path / "protected.docx"
    prepared = gateway.prepare_docx(source, output_path=local)
    try:
        expected_safe = "Заявка\n\nTo: [EMAIL_1]" + suffix
        assert prepared.text == read_docx_text(local) == expected_safe
        out = tmp_path / "restored.docx"
        result = gateway.restore_docx(local, context=prepared.context, output_path=out)
        assert result.text == read_docx_text(out) == expected
    finally:
        gateway.discard(prepared.context)


def test_sparse_register(gateway: PrivacyGateway, tmp_path: Path) -> None:
    source = tmp_path / "register.xlsx"
    source.write_bytes(_package(_xlsx()))
    prefix = [["A1", "Заявка"], ["C1", ""], ["A3", "00123"]]
    expected = [*prefix, ["B3", "case@example.test"]]
    assert json.loads(read_xlsx_projection(source)) == expected
    local = tmp_path / "protected.xlsx"
    prepared = gateway.prepare_xlsx(source, output_path=local)
    try:
        assert json.loads(prepared.text) == [*prefix, ["B3", "[EMAIL_1]"]]
        assert read_xlsx_projection(local) == prepared.text
        out = tmp_path / "restored.xlsx"
        result = gateway.restore_xlsx(local, context=prepared.context, output_path=out)
        assert (
            json.loads(result.text) == json.loads(read_xlsx_projection(out)) == expected
        )
    finally:
        gateway.discard(prepared.context)


def _assert_blocked(error: DetectionError, source: Path, original: bytes) -> None:
    assert error.status == "BLOCKED"
    assert source.name not in str(error)
    assert "example.test" not in str(error)
    assert source.read_bytes() == original
    assert not list((source.parent / "work").rglob("*"))


@pytest.mark.parametrize(
    ("feature", "xml"),
    [
        (
            "hidden",
            "<w:p><w:r><w:rPr><w:vanish/></w:rPr>"
            "<w:t>hidden@example.test</w:t></w:r></w:p>",
        ),
        (
            "revision",
            '<w:p><w:del w:id="1" w:author="Test"><w:r>'
            "<w:delText>old@example.test</w:delText></w:r></w:del></w:p>",
        ),
        ("unreferenced-footer", ""),
    ],
    ids=["hidden", "revision", "unreferenced-footer"],
)
def test_letter_refusal(
    gateway: PrivacyGateway,
    tmp_path: Path,
    feature: str,
    xml: str,
) -> None:
    parts = _docx(xml)
    if feature == "unreferenced-footer":
        parts["word/footer1.xml"] = (
            b'<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            b"<w:p><w:r><w:t>extra@example.test</w:t></w:r></w:p></w:ftr>"
        )
    original = _package(parts)
    source = tmp_path / "letter.docx"
    source.write_bytes(original)
    out = tmp_path / "protected.docx"
    with pytest.raises(DetectionError) as error:
        gateway.prepare_docx(source, output_path=out)
    _assert_blocked(error.value, source, original)
    assert not out.exists()


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('<row r="3">', '<row r="3" hidden="1">'),
        (
            "</sheetData>",
            '</sheetData><mergeCells count="1"><mergeCell ref="A1:B1"/></mergeCells>',
        ),
        ('t="inlineStr"><is><t>00123</t></is>', 't="n"><v>123</v>'),
        ('t="inlineStr"><is><t>00123</t></is>', 't="n"><f>1+2</f><v>3</v>'),
    ],
    ids=["hidden-row", "merged-heading", "number", "formula-with-cache"],
)
def test_register_refusal(
    gateway: PrivacyGateway,
    tmp_path: Path,
    old: str,
    new: str,
) -> None:
    parts = _xlsx()
    name = "xl/worksheets/sheet1.xml"
    assert parts[name].count(old.encode()) == 1
    parts[name] = parts[name].replace(old.encode(), new.encode())
    _refuse_register(gateway, tmp_path, parts)


@pytest.mark.parametrize("visibility", ["visible", "hidden"])
def test_second_sheet_refusal(
    gateway: PrivacyGateway,
    tmp_path: Path,
    visibility: str,
) -> None:
    # The visible example uses a custom name. The hidden one has a valid name.
    name = "Contacts" if visibility == "visible" else "Sheet2"
    parts = _xlsx()
    parts["xl/worksheets/sheet2.xml"] = write_xlsx_xml([("A1", "second@example.test")])[
        "xl/worksheets/sheet1.xml"
    ]
    additions = {
        "xl/workbook.xml": (
            "</sheets>",
            f'<sheet name="{name}" sheetId="2" state="{visibility}" r:id="rId2"/>',
        ),
        "xl/_rels/workbook.xml.rels": (
            "</Relationships>",
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet2.xml"/>',
        ),
        "[Content_Types].xml": (
            "</Types>",
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>',
        ),
    }
    for name, (end, entry) in additions.items():
        assert parts[name].count(end.encode()) == 1
        parts[name] = parts[name].replace(end.encode(), (entry + end).encode())
    _refuse_register(gateway, tmp_path, parts)


def _refuse_register(
    gateway: PrivacyGateway,
    tmp_path: Path,
    parts: dict[str, bytes],
) -> None:
    original = _package(parts)
    source = tmp_path / "register.xlsx"
    source.write_bytes(original)
    out = tmp_path / "protected.xlsx"
    with pytest.raises(DetectionError) as error:
        gateway.prepare_xlsx(source, output_path=out)
    _assert_blocked(error.value, source, original)
    assert not out.exists()


_LINES = ("Заявка", "case@example.test")


def _two_pages(page: bytes) -> bytes:
    """Duplicate the fixture's page object and rebuild the classic xref."""
    content, trailer = page.rsplit(b"\nxref\n", 1)
    records = trailer.splitlines()
    offsets = [int(line[:10]) for line in records[2 : records.index(b"trailer")]]
    offsets.append(len(content) + 1)
    objects = [(content + b"\n")[a:b] for a, b in zip(offsets, offsets[1:])]
    number = len(objects) + 1
    assert objects[1].count(b"/Kids [3 0 R] /Count 1") == 1
    objects[1] = objects[1].replace(
        b"/Kids [3 0 R] /Count 1",
        f"/Kids [3 0 R {number} 0 R] /Count 2".encode(),
    )
    objects.append(objects[2].replace(b"3 0 obj", f"{number} 0 obj".encode(), 1))
    body = bytearray(page[: offsets[0]])
    table = [f"xref\n0 {number + 1}\n0000000000 65535 f \n"]
    for obj in objects:
        table.append(f"{len(body):010d} 00000 n \n")
        body.extend(obj)
    table.append(
        f"trailer\n<< /Size {number + 1} /Root 1 0 R >>\n"
        f"startxref\n{len(body)}\n%%EOF\n"
    )
    return bytes(body) + "".join(table).encode()


def _scan() -> bytes:
    pytest.importorskip("PIL")
    from PIL import Image, ImageDraw, ImageFont

    jpeg = io.BytesIO()
    with Image.new("RGB", (512, 120), "white") as image:
        font = ImageFont.truetype(str(FIXED_FONT), 28)
        ImageDraw.Draw(image).multiline_text(
            (10, 8),
            "\n".join(_LINES),
            fill="black",
            font=font,
            spacing=15,
        )
        image.save(jpeg, format="JPEG", quality=95)
    return make_scan_pdf(jpeg.getvalue(), 512, 120)


@pytest.mark.parametrize(
    ("mode", "case"),
    [
        ("digital", "accepted"),
        ("digital", "cancel"),
        ("digital", "two-pages"),
        ("digital", "invisible"),
        ("scan", "accepted"),
        ("scan", "cancel"),
        ("scan", "two-pages"),
        ("scan", "uncertain"),
        ("scan", "omitted-line"),
    ],
)
def test_pdf_intake(
    gateway: PrivacyGateway,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    case: str,
) -> None:
    pytest.importorskip("PIL")
    if mode == "digital":
        pytest.importorskip("pypdfium2")
    source = tmp_path / "request.pdf"
    data = make_digital_pdf(_LINES) if mode == "digital" else _scan()
    if case == "invisible":
        commands = encode_lines(_LINES)
        assert b"/F1 12 Tf" in commands
        invisible = commands.replace(b"/F1 12 Tf", b"/F1 12 Tf\n3 Tr", 1)
        data = _page_bytes(invisible, FIXED_FONT.read_bytes())
    if case == "two-pages":
        data = _two_pages(data)
    source.write_bytes(data)
    raster: list[bytes] = []
    reviewed: list[str] = []
    previews: list[bytes] = []

    def recognize(
        png: bytes, config: ImageOCRConfig, temp_root: Path, *, workspace_limit: int,
    ) -> bytes:
        # A controlled OCR response tests the review boundary, not engine accuracy.
        raster.append(png)
        score = 69 if case == "uncertain" else 96
        rows = (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
            "left\ttop\twidth\theight\tconf\ttext\n"
            f"5\t1\t1\t1\t1\t1\t10\t8\t110\t30\t{score}\tЗаявка\n"
        )
        if case != "omitted-line":
            rows += "5\t1\t1\t1\t2\t1\t10\t55\t300\t30\t96\tcase@example.test\n"
        return rows.encode()

    def review(snapshot: PdfReview | ImageReview) -> bool:
        reviewed.append(snapshot.transcript)
        previews.append(snapshot.png)
        return case != "cancel" and snapshot.transcript == "Заявка\ncase@example.test"

    monkeypatch.setattr("allonym.pdf_scan_ocr._tesseract", recognize)

    def prepare() -> PreparedPayload:
        if mode == "digital":
            return gateway.prepare_pdf(source, review=review)
        digest = "0" * 64
        config = ImageOCRConfig(tmp_path / "ocr.exe", tmp_path, digest, digest, digest)
        return gateway.prepare_pdf_scan(source, config=config, review=review)

    if case == "accepted":
        prepared = prepare()
        try:
            assert prepared.text == "Заявка\n[EMAIL_1]"
            restored = gateway.restore(prepared.text, context=prepared.context)
            assert restored.text == "Заявка\ncase@example.test"
        finally:
            gateway.discard(prepared.context)
    else:
        with pytest.raises(DetectionError) as error:
            prepare()
        _assert_blocked(error.value, source, data)
    if case in {"accepted", "cancel"}:
        assert reviewed == ["Заявка\ncase@example.test"]
    elif case == "omitted-line":
        assert reviewed == ["Заявка"]
    else:
        assert not reviewed
    assert len(raster) == int(mode == "scan" and case != "two-pages")
    if mode == "scan" and reviewed:
        assert previews == raster
