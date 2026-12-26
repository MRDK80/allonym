"""Bounded ZIP transport for the explicit three-part DOCX profile."""

from __future__ import annotations

import stat
import struct
import zipfile
import zlib
from dataclasses import dataclass
from io import BytesIO
from typing import NamedTuple

MAX_DOCX_BYTES = 2 * 1024 * 1024
_CONTROL_PART_BYTES = 16 * 1024
_PARTS = ("[Content_Types].xml", "_rels/.rels", "word/document.xml")
_PART_NAMES = {part.encode("ascii"): part for part in _PARTS}

_END = struct.Struct("<4s4H2IH")
_CENTRAL = struct.Struct("<4s6H3I5H2I")
_LOCAL = struct.Struct("<4s5H3I2H")
_UTF8_NAMES = 0x0800
_DEFLATE_LEVEL = 0x0006
_DOS_NON_FILE = 0x18


class DocxPackageError(ValueError):
    """ZIP layer rejection with no file paths or values in diagnostics."""


class _PartHeader(NamedTuple):
    """Fields shared by the central and local headers, in wire order."""

    version: int
    flags: int
    method: int
    modified_time: int
    modified_date: int
    crc: int
    compressed_size: int
    raw_size: int


@dataclass(frozen=True)
class _Part:
    name: str
    local_start: int
    header: _PartHeader


def _part_limit(name: str) -> int:
    return MAX_DOCX_BYTES if name == "word/document.xml" else _CONTROL_PART_BYTES


def _central_parts(payload: bytes, start: int, end: int) -> list[_Part]:
    position = start
    seen: set[str] = set()
    parts: list[_Part] = []
    total = 0

    for _ in _PARTS:
        if position + _CENTRAL.size > end:
            raise DocxPackageError("Invalid DOCX central directory.")
        (
            signature, _, version, flags, method, mod_time, mod_date,
            crc, size, raw_size, name_length, extra_length, comment_length,
            disk, internal_attr, external_attr, local_start,
        ) = _CENTRAL.unpack_from(payload, position)
        name_start = position + _CENTRAL.size
        position = name_start + name_length
        if (
            signature != b"PK\x01\x02"
            or position > end
            or extra_length or comment_length or disk
        ):
            raise DocxPackageError("Unsupported DOCX central directory entry.")
        name = _PART_NAMES.get(payload[name_start:position])
        if name is None or name in seen:
            raise DocxPackageError("Unsupported or duplicate DOCX part.")
        seen.add(name)

        if (
            internal_attr not in (0, 1)
            or external_attr & _DOS_NON_FILE
            or stat.S_IFMT(external_attr >> 16) not in (0, stat.S_IFREG)
        ):
            raise DocxPackageError("Unsupported DOCX part attributes.")
        total += raw_size
        if raw_size > _part_limit(name) or total > MAX_DOCX_BYTES:
            raise DocxPackageError("DOCX parts exceed the decoded byte limit.")
        allowed_flags = _UTF8_NAMES
        if method == zipfile.ZIP_DEFLATED:
            allowed_flags |= _DEFLATE_LEVEL
        if (
            not 10 <= version <= 20 or flags & ~allowed_flags
            or method not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or (method == zipfile.ZIP_STORED and size != raw_size)
            or (method == zipfile.ZIP_DEFLATED and version != 20)
        ):
            raise DocxPackageError("Unsupported DOCX compression or ZIP flags.")
        header = _PartHeader(
            version, flags, method, mod_time, mod_date, crc, size, raw_size
        )
        parts.append(_Part(name, local_start, header))

    if position != end:
        raise DocxPackageError("Invalid DOCX central directory coverage.")
    return parts


def _decode_part(compressed: bytes, part: _Part) -> bytes:
    if part.header.method == zipfile.ZIP_STORED:
        data = compressed
    else:
        try:
            inflater = zlib.decompressobj(-zlib.MAX_WBITS)
            data = inflater.decompress(compressed, part.header.raw_size + 1)
        except zlib.error:
            raise DocxPackageError("Invalid DOCX deflate stream.") from None
        if not inflater.eof or inflater.unconsumed_tail or inflater.unused_data:
            raise DocxPackageError("Invalid DOCX deflate stream boundary.")
    if len(data) != part.header.raw_size or zlib.crc32(data) != part.header.crc:
        raise DocxPackageError("DOCX part failed length or CRC validation.")
    return data


def read_docx_parts(payload: bytes) -> dict[str, bytes]:
    """Verify one snapshot and read its actual decompressed parts in memory."""
    if len(payload) > MAX_DOCX_BYTES:
        raise DocxPackageError("DOCX exceeds the encoded byte limit.")
    central_end = len(payload) - _END.size
    if central_end < 0:
        raise DocxPackageError("Invalid DOCX end record.")
    signature, disk, disk_start, count_here, count, size, start, comment = (
        _END.unpack_from(payload, central_end)
    )
    if (
        signature != b"PK\x05\x06" or disk or disk_start or comment
        or count != len(_PARTS) or count_here != count
        or start + size != central_end
    ):
        raise DocxPackageError("Invalid DOCX end record.")

    parts = _central_parts(payload, start, central_end)
    compressed_ranges: list[tuple[_Part, int, int]] = []
    position = 0
    for part in sorted(parts, key=lambda p: p.local_start):
        if part.local_start != position or position + _LOCAL.size > start:
            raise DocxPackageError("Invalid DOCX local part coverage.")
        signature, *fields, name_length, extra_length = _LOCAL.unpack_from(
            payload, position
        )
        name_start = position + _LOCAL.size
        data_start = name_start + name_length
        data_end = data_start + part.header.compressed_size
        if (
            signature != b"PK\x03\x04" or extra_length or data_end > start
            or tuple(fields) != part.header
            or payload[name_start:data_start] != part.name.encode("ascii")
        ):
            raise DocxPackageError("Inconsistent DOCX local part header.")
        compressed_ranges.append((part, data_start, data_end))
        position = data_end
    if position != start:
        raise DocxPackageError("Invalid DOCX local part coverage.")

    return {
        part.name: _decode_part(payload[data_start:data_end], part)
        for part, data_start, data_end in compressed_ranges
    }


def write_docx_parts(parts: dict[str, bytes]) -> bytes:
    """Build the minimal package from fresh parts and fixed metadata."""
    if parts.keys() != set(_PARTS):
        raise DocxPackageError("Unsupported DOCX output parts.")
    if (
        any(len(data) > _part_limit(name) for name, data in parts.items())
        or sum(map(len, parts.values())) > MAX_DOCX_BYTES
    ):
        raise DocxPackageError("DOCX parts exceed the decoded byte limit.")

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", allowZip64=False) as archive:
        for name in _PARTS:
            item = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            item.create_system = 0
            item.external_attr = 0x20
            archive.writestr(item, parts[name], compress_type=zipfile.ZIP_STORED)
    data = buffer.getvalue()
    if len(data) > MAX_DOCX_BYTES:
        raise DocxPackageError("DOCX exceeds the encoded byte limit.")
    return data
