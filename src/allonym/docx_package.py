"""Bounded ZIP transport for the explicit three-part DOCX profile."""

from __future__ import annotations

from ._ooxml_package import MAX_PACKAGE_BYTES, PackageProfile, read_parts, write_parts

MAX_DOCX_BYTES = MAX_PACKAGE_BYTES


class DocxPackageError(ValueError):
    """ZIP layer rejection with no file paths or values in diagnostics."""


_PROFILE = PackageProfile(
    "DOCX",
    DocxPackageError,
    required_parts=("[Content_Types].xml", "_rels/.rels", "word/document.xml"),
    control_parts=frozenset({"[Content_Types].xml", "_rels/.rels"}),
)


def read_docx_parts(payload: bytes) -> dict[str, bytes]:
    """Verify one snapshot and read its actual decompressed parts in memory."""
    return read_parts(payload, _PROFILE)


def write_docx_parts(parts: dict[str, bytes]) -> bytes:
    """Build the minimal package from fresh parts and fixed metadata."""
    return write_parts(parts, _PROFILE)
