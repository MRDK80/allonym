"""Synthetic ZIP envelope coverage for the minimal DOCX contract."""

from __future__ import annotations

import stat
import struct
import zipfile
from io import BytesIO

import pytest

from allonym.docx_package import (
    MAX_DOCX_BYTES,
    DocxPackageError,
    read_docx_parts,
    write_docx_parts,
)

_PARTS = {
    "[Content_Types].xml": b"synthetic type declarations",
    "_rels/.rels": b"synthetic relationship",
    "word/document.xml": b"synthetic document",
}


def _archive(
    parts: dict[str, bytes],
    *,
    method: int = zipfile.ZIP_STORED,
    comment: bytes = b"",
    part_metadata: dict[str, int | bytes] | None = None,
) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=method) as archive:
        for index, (name, data) in enumerate(parts.items()):
            entry = zipfile.ZipInfo(name)
            entry.compress_type = method
            if index == 0 and part_metadata is not None:
                for key, value in part_metadata.items():
                    setattr(entry, key, value)
            archive.writestr(entry, data)
        archive.comment = comment
    return output.getvalue()


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_reads_both_supported_zip_methods_in_any_part_order(method: int) -> None:
    parts = dict(reversed(list(_PARTS.items())))
    assert read_docx_parts(_archive(parts, method=method)) == _PARTS


def test_output_is_deterministic_and_has_fixed_zip_metadata() -> None:
    package = write_docx_parts(_PARTS)
    assert package == write_docx_parts(dict(reversed(list(_PARTS.items()))))
    assert read_docx_parts(package) == _PARTS
    with zipfile.ZipFile(BytesIO(package)) as archive:
        assert archive.namelist() == list(_PARTS)
        assert not archive.comment
        for part in archive.infolist():
            assert part.date_time == (1980, 1, 1, 0, 0, 0)
            assert not part.extra and not part.comment
            assert part.external_attr == 0x20


@pytest.mark.parametrize(
    "extra_name",
    [
        "docProps/core.xml",
        "word/",
        "word/../word/document.xml",
        "Word/document.xml",
    ],
)
def test_refuses_any_nonprofile_part(extra_name: str) -> None:
    with pytest.raises(DocxPackageError):
        read_docx_parts(_archive({**_PARTS, extra_name: b"synthetic extra"}))


def test_refuses_duplicates_and_missing_required_parts() -> None:
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in list(_PARTS.items())[:2]:
            archive.writestr(name, data)
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("_rels/.rels", b"duplicate synthetic relationship")
    with pytest.raises(DocxPackageError, match="duplicate"):
        read_docx_parts(output.getvalue())


@pytest.mark.parametrize(
    "metadata",
    [
        {"external_attr": stat.S_IFLNK << 16},
        {"external_attr": 0x10},
        {"comment": b"part comment"},
        {"extra": b"\xFE\xCA\x00\x00"},
    ],
)
def test_refuses_extra_metadata_and_nonfiles(
    metadata: dict[str, int | bytes],
) -> None:
    with pytest.raises(DocxPackageError):
        read_docx_parts(_archive(_PARTS, part_metadata=metadata))


def test_refuses_zip_comments_and_bytes_outside_the_archive() -> None:
    package = write_docx_parts(_PARTS)
    for payload in (
        b"prefix" + package,
        package + b"suffix",
        package[:-1],
        _archive(_PARTS, comment=b"archive comment"),
    ):
        with pytest.raises(DocxPackageError):
            read_docx_parts(payload)


def test_refuses_inconsistent_local_and_central_headers() -> None:
    payload = bytearray(write_docx_parts(_PARTS))
    # Alter the local general-purpose flags only.
    struct.pack_into("<H", payload, 6, 0x0800)
    with pytest.raises(DocxPackageError, match="local part header"):
        read_docx_parts(bytes(payload))


def test_refuses_changed_stored_contents() -> None:
    payload = write_docx_parts(_PARTS)
    changed = payload.replace(b"synthetic document", b"synthetic changed!")
    assert len(changed) == len(payload)
    with pytest.raises(DocxPackageError, match="CRC"):
        read_docx_parts(changed)


def test_enforces_encoded_total_and_control_part_budgets() -> None:
    with pytest.raises(DocxPackageError, match="encoded"):
        read_docx_parts(b"x" * (MAX_DOCX_BYTES + 1))

    for parts in (
        {**_PARTS, "_rels/.rels": b"x" * (16 * 1024 + 1)},
        {**_PARTS, "word/document.xml": b"x" * MAX_DOCX_BYTES},
    ):
        with pytest.raises(DocxPackageError, match="decoded"):
            read_docx_parts(_archive(parts, method=zipfile.ZIP_DEFLATED))
        with pytest.raises(DocxPackageError, match="decoded"):
            write_docx_parts(parts)
