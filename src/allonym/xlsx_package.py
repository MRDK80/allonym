"""Bounded ZIP transport for the explicit local XLSX profile."""

from __future__ import annotations

from ._ooxml_package import MAX_PACKAGE_BYTES, PackageProfile, read_parts, write_parts

MAX_XLSX_BYTES = MAX_PACKAGE_BYTES
MAX_XLSX_SHEETS = 8
XLSX_SHEET_PARTS = tuple(
    f"xl/worksheets/sheet{i}.xml" for i in range(1, MAX_XLSX_SHEETS + 1)
)

_CONTROL_PARTS = (
    "[Content_Types].xml",
    "_rels/.rels",
    "xl/workbook.xml",
    "xl/_rels/workbook.xml.rels",
)


class XlsxPackageError(ValueError):
    """ZIP layer rejection with no file paths or values in diagnostics."""


_PROFILE = PackageProfile(
    "XLSX",
    XlsxPackageError,
    required_parts=(*_CONTROL_PARTS, XLSX_SHEET_PARTS[0]),
    control_parts=frozenset(_CONTROL_PARTS),
    optional_parts=(*XLSX_SHEET_PARTS[1:], "xl/sharedStrings.xml"),
)


def read_xlsx_parts(payload: bytes) -> dict[str, bytes]:
    """Verify one snapshot and read its actual decompressed parts in memory."""
    return read_parts(payload, _PROFILE)


def write_xlsx_parts(parts: dict[str, bytes]) -> bytes:
    """Build the package from fresh parts and fixed ZIP metadata."""
    return write_parts(parts, _PROFILE)
