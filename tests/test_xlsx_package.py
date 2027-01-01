"""Synthetic coverage for the XLSX package inventory and resource limits."""

from __future__ import annotations

import zipfile
from io import BytesIO

import pytest

from allonym.xlsx_package import (
    MAX_XLSX_BYTES,
    XlsxPackageError,
    read_xlsx_parts,
    write_xlsx_parts,
)

_WORKSHEET = "xl/worksheets/sheet1.xml"
_SHARED_STRINGS = "xl/sharedStrings.xml"
_PARTS = {
    "[Content_Types].xml": b"synthetic type declarations",
    "_rels/.rels": b"synthetic root relationships",
    "xl/workbook.xml": b"synthetic workbook",
    "xl/_rels/workbook.xml.rels": b"synthetic workbook relationships",
    _WORKSHEET: b"synthetic worksheet",
}


def _archive(parts: dict[str, bytes]) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in parts.items():
            archive.writestr(name, value)
    return output.getvalue()


@pytest.mark.parametrize("with_shared_strings", [False, True])
def test_reads_both_supported_inventories(with_shared_strings: bool) -> None:
    parts = dict(reversed(list(_PARTS.items())))
    if with_shared_strings:
        parts[_SHARED_STRINGS] = b"synthetic shared strings"

    assert read_xlsx_parts(_archive(parts)) == parts
    package = write_xlsx_parts(parts)
    assert read_xlsx_parts(package) == parts
    assert package == write_xlsx_parts(dict(reversed(list(parts.items()))))


def test_optional_part_does_not_replace_a_required_part() -> None:
    parts = {**_PARTS, _SHARED_STRINGS: b"synthetic shared strings"}
    del parts[_WORKSHEET]

    with pytest.raises(XlsxPackageError, match="Missing required XLSX part"):
        read_xlsx_parts(_archive(parts))
    with pytest.raises(XlsxPackageError, match="Unsupported XLSX output parts"):
        write_xlsx_parts(parts)


@pytest.mark.parametrize(
    "extra_name",
    [
        "docProps/core.xml",
        "xl/worksheets/sheet9.xml",
        "xl/worksheets/Sheet1.xml",
        "xl/externalLinks/externalLink1.xml",
    ],
)
def test_refuses_any_part_outside_the_inventory(extra_name: str) -> None:
    parts = {**_PARTS, extra_name: b"synthetic extra"}
    with pytest.raises(XlsxPackageError, match="Unsupported or duplicate XLSX part"):
        read_xlsx_parts(_archive(parts))
    with pytest.raises(XlsxPackageError, match="Unsupported XLSX output parts"):
        write_xlsx_parts(parts)


@pytest.mark.parametrize(
    "oversized_parts",
    [
        {"xl/workbook.xml": b"x" * (16 * 1024 + 1)},
        {
            _WORKSHEET: b"x" * (MAX_XLSX_BYTES // 2),
            _SHARED_STRINGS: b"x" * (MAX_XLSX_BYTES // 2),
        },
    ],
)
def test_enforces_control_and_total_decoded_limits(
    oversized_parts: dict[str, bytes],
) -> None:
    parts = {**_PARTS, **oversized_parts}
    with pytest.raises(XlsxPackageError, match="decoded byte limit"):
        read_xlsx_parts(_archive(parts))
    with pytest.raises(XlsxPackageError, match="decoded byte limit"):
        write_xlsx_parts(parts)


def test_refuses_bytes_changed_after_serialization() -> None:
    archive = write_xlsx_parts(_PARTS)
    changed = archive.replace(b"synthetic worksheet", b"synthetic workspace")
    assert len(changed) == len(archive) and changed != archive
    with pytest.raises(XlsxPackageError, match="CRC"):
        read_xlsx_parts(changed)
