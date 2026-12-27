"""Bounded physical ZIP checks shared by the explicit OOXML profiles."""

from __future__ import annotations

import stat
import struct
import zipfile
import zlib
from dataclasses import dataclass
from io import BytesIO
from typing import NamedTuple

MAX_PACKAGE_BYTES = 2 * 1024 * 1024
_CONTROL_PART_BYTES = 16 * 1024

_END = struct.Struct("<4s4H2IH")
_CENTRAL = struct.Struct("<4s6H3I5H2I")
_LOCAL = struct.Struct("<4s5H3I2H")
_UTF8_NAMES = 0x0800
_DEFLATE_LEVEL = 0x0006
_DOS_NON_FILE = 0x18


@dataclass(frozen=True)
class PackageProfile:
    """Fixed ZIP part inventory and content-independent rejection type."""

    format_name: str
    error: type[ValueError]
    required_parts: tuple[str, ...]
    control_parts: frozenset[str]
    optional_parts: tuple[str, ...] = ()

    @property
    def allowed_parts(self) -> tuple[str, ...]:
        return self.required_parts + self.optional_parts

    def part_limit(self, name: str) -> int:
        return _CONTROL_PART_BYTES if name in self.control_parts else MAX_PACKAGE_BYTES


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


def _central_parts(
    payload: bytes, start: int, end: int, count: int, profile: PackageProfile
) -> list[_Part]:
    position = start
    seen: set[str] = set()
    parts: list[_Part] = []
    total = 0

    part_names = {name.encode("ascii"): name for name in profile.allowed_parts}
    for _ in range(count):
        if position + _CENTRAL.size > end:
            raise profile.error(f"Invalid {profile.format_name} central directory.")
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
            raise profile.error(
                f"Unsupported {profile.format_name} central directory entry."
            )
        name = part_names.get(payload[name_start:position])
        if name is None or name in seen:
            raise profile.error(f"Unsupported or duplicate {profile.format_name} part.")
        seen.add(name)

        if (
            internal_attr not in (0, 1)
            or external_attr & _DOS_NON_FILE
            or stat.S_IFMT(external_attr >> 16) not in (0, stat.S_IFREG)
        ):
            raise profile.error(f"Unsupported {profile.format_name} part attributes.")
        total += raw_size
        if raw_size > profile.part_limit(name) or total > MAX_PACKAGE_BYTES:
            raise profile.error(
                f"{profile.format_name} parts exceed the decoded byte limit."
            )
        allowed_flags = _UTF8_NAMES
        if method == zipfile.ZIP_DEFLATED:
            allowed_flags |= _DEFLATE_LEVEL
        if (
            not 10 <= version <= 20 or flags & ~allowed_flags
            or method not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or (method == zipfile.ZIP_STORED and size != raw_size)
            or (method == zipfile.ZIP_DEFLATED and version != 20)
        ):
            raise profile.error(
                f"Unsupported {profile.format_name} compression or ZIP flags."
            )
        header = _PartHeader(
            version, flags, method, mod_time, mod_date, crc, size, raw_size
        )
        parts.append(_Part(name, local_start, header))

    if position != end:
        raise profile.error(
            f"Invalid {profile.format_name} central directory coverage."
        )
    if not seen.issuperset(profile.required_parts):
        raise profile.error(f"Missing required {profile.format_name} part.")
    return parts


def _decode_part(compressed: bytes, part: _Part, profile: PackageProfile) -> bytes:
    if part.header.method == zipfile.ZIP_STORED:
        data = compressed
    else:
        try:
            inflater = zlib.decompressobj(-zlib.MAX_WBITS)
            data = inflater.decompress(compressed, part.header.raw_size + 1)
        except zlib.error:
            raise profile.error(
                f"Invalid {profile.format_name} deflate stream."
            ) from None
        if not inflater.eof or inflater.unconsumed_tail or inflater.unused_data:
            raise profile.error(
                f"Invalid {profile.format_name} deflate stream boundary."
            )
    if len(data) != part.header.raw_size or zlib.crc32(data) != part.header.crc:
        raise profile.error(
            f"{profile.format_name} part failed length or CRC validation."
        )
    return data


def read_parts(payload: bytes, profile: PackageProfile) -> dict[str, bytes]:
    """Verify one snapshot and read its actual decompressed parts in memory."""
    if len(payload) > MAX_PACKAGE_BYTES:
        raise profile.error(f"{profile.format_name} exceeds the encoded byte limit.")
    central_end = len(payload) - _END.size
    if central_end < 0:
        raise profile.error(f"Invalid {profile.format_name} end record.")
    signature, disk, disk_start, count_here, count, size, start, comment = (
        _END.unpack_from(payload, central_end)
    )
    if (
        signature != b"PK\x05\x06" or disk or disk_start or comment
        or not len(profile.required_parts) <= count <= len(profile.allowed_parts)
        or count_here != count
        or start + size != central_end
    ):
        raise profile.error(f"Invalid {profile.format_name} end record.")

    parts = _central_parts(payload, start, central_end, count, profile)
    compressed_ranges: list[tuple[_Part, int, int]] = []
    position = 0
    for part in sorted(parts, key=lambda p: p.local_start):
        if part.local_start != position or position + _LOCAL.size > start:
            raise profile.error(f"Invalid {profile.format_name} local part coverage.")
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
            raise profile.error(
                f"Inconsistent {profile.format_name} local part header."
            )
        compressed_ranges.append((part, data_start, data_end))
        position = data_end
    if position != start:
        raise profile.error(f"Invalid {profile.format_name} local part coverage.")

    return {
        part.name: _decode_part(payload[data_start:data_end], part, profile)
        for part, data_start, data_end in compressed_ranges
    }


def write_parts(parts: dict[str, bytes], profile: PackageProfile) -> bytes:
    """Build the minimal package from fresh parts and fixed metadata."""
    if not set(profile.required_parts) <= parts.keys() <= set(profile.allowed_parts):
        raise profile.error(f"Unsupported {profile.format_name} output parts.")
    if (
        any(len(data) > profile.part_limit(name) for name, data in parts.items())
        or sum(map(len, parts.values())) > MAX_PACKAGE_BYTES
    ):
        raise profile.error(
            f"{profile.format_name} parts exceed the decoded byte limit."
        )

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", allowZip64=False) as archive:
        for name in profile.allowed_parts:
            if name not in parts:
                continue
            item = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            item.create_system = 0
            item.external_attr = 0x20
            archive.writestr(item, parts[name], compress_type=zipfile.ZIP_STORED)
    data = buffer.getvalue()
    if len(data) > MAX_PACKAGE_BYTES:
        raise profile.error(f"{profile.format_name} exceeds the encoded byte limit.")
    return data
