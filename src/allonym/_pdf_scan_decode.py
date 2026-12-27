"""Bounded decode worker for the ADR-620 single baseline JPEG raster."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.metadata import version

from allonym._image_decode import _deny_network, normalize
from allonym.image_intake import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MAX_IMAGE_SIDE

_MAX_PNG_BYTES = 40 * 1024 * 1024
_HEADER_MARKERS = frozenset((0xE0, 0xDB, 0xC4, 0xC0, 0xDD, 0xDA))


@dataclass(frozen=True)
class _Component:
    horizontal: int
    vertical: int
    quantizer: int


class _ScanBits:
    """Track only entropy framing. Pillow independently decodes the pixels."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.position = 0
        self.limit = 8 * len(data)

    def peek_byte(self) -> int | None:
        if self.position + 8 > self.limit:
            return None
        index, shift = divmod(self.position, 8)
        return (
            ((self.data[index] << shift) | (self.data[index + 1] >> (8 - shift))) & 255
            if shift
            else self.data[index]
        )

    def bit(self) -> int:
        index, shift = divmod(self.position, 8)
        self.skip(1)
        return (self.data[index] >> (7 - shift)) & 1

    def skip(self, count: int) -> None:
        self.position += count
        if self.position > self.limit:
            raise ValueError("Incomplete PDF scan JPEG entropy data.")

    def check_padding(self) -> None:
        remaining = self.limit - self.position
        if remaining > 7 or (
            remaining and self.data[-1] & ((1 << remaining) - 1) != (1 << remaining) - 1
        ):
            raise ValueError("Invalid PDF scan JPEG entropy padding.")


class _Huffman:
    def __init__(self, counts: bytes, symbols: bytes) -> None:
        self.codes: dict[int, int] = {}
        self.prefixes: list[tuple[int, int] | None] = [None] * 256
        index = 0
        code = 0
        for length, count in enumerate(counts, start=1):
            # JPEG reserves the all-ones sequence for scan padding.
            if code + count >= 1 << length:
                raise ValueError("Invalid PDF scan JPEG Huffman table.")
            for value in range(code, code + count):
                symbol = symbols[index]
                index += 1
                self.codes[(1 << length) | value] = symbol
                if length <= 8:
                    shift = 8 - length
                    for prefix in range(value << shift, (value + 1) << shift):
                        self.prefixes[prefix] = (length, symbol)
            code = (code + count) << 1

    def read(self, bits: _ScanBits) -> int:
        prefix = bits.peek_byte()
        short = self.prefixes[prefix] if prefix is not None else None
        if short is not None:
            length, symbol = short
            bits.skip(length)
            return symbol
        code = 1
        for _ in range(16):
            code = (code << 1) | bits.bit()
            if code in self.codes:
                return self.codes[code]
        raise ValueError("Invalid PDF scan JPEG Huffman code.")


def _header_segment(data: bytes, offset: int) -> tuple[int, bytes, int]:
    if data[offset] != 255:
        raise ValueError("Invalid PDF scan JPEG header.")
    marker_position = offset + 1
    while marker_position < len(data) and data[marker_position] == 255:
        marker_position += 1
    if marker_position + 3 > len(data):
        raise ValueError("Incomplete PDF scan JPEG header.")
    marker = data[marker_position]
    if marker not in _HEADER_MARKERS:
        raise ValueError("Unsupported PDF scan JPEG marker.")
    start = marker_position + 3
    end = marker_position + 1 + int.from_bytes(data[marker_position + 1 : start])
    if not start < end <= len(data) - 2:
        raise ValueError("Invalid PDF scan JPEG segment length.")
    return marker, data[start:end], end


def _check_jfif(payload: bytes) -> None:
    if (
        len(payload) != 14
        or payload[:5] != b"JFIF\0"
        or payload[5] != 1
        or payload[6] > 2
        or payload[7] > 2
        or payload[8:10] == b"\0\0"
        or payload[10:12] == b"\0\0"
        or payload[12:] != b"\0\0"
    ):
        raise ValueError("Unsupported PDF scan JFIF header.")


def _quantizers(payload: bytes, tables: set[int]) -> None:
    if len(payload) % 65:
        raise ValueError("Invalid PDF scan JPEG quantization segment.")
    for start in range(0, len(payload), 65):
        table = payload[start]
        if table > 3 or table in tables or 0 in payload[start + 1 : start + 65]:
            raise ValueError("Invalid PDF scan JPEG quantization table.")
        tables.add(table)


def _huffman_tables(payload: bytes, tables: dict[int, _Huffman]) -> None:
    start = 0
    while start < len(payload):
        table = payload[start]
        if table not in (0x00, 0x01, 0x10, 0x11) or table in tables:
            raise ValueError("Unsupported PDF scan JPEG Huffman table.")
        counts = payload[start + 1 : start + 17]
        end = start + 17 + sum(counts)
        if len(counts) != 16 or not start + 17 < end <= len(payload):
            raise ValueError("Invalid PDF scan JPEG Huffman segment.")
        symbols = payload[start + 17 : end]
        if len(set(symbols)) != len(symbols) or (
            any(symbol > 11 for symbol in symbols)
            if table < 16
            else any(
                (symbol & 15) > 10 or ((symbol & 15) == 0 and symbol not in (0, 0xF0))
                for symbol in symbols
            )
        ):
            raise ValueError("Invalid PDF scan JPEG Huffman symbols.")
        tables[table] = _Huffman(counts, symbols)
        start = end


def _frame(
    payload: bytes,
    size: tuple[int, int],
    mode: str,
) -> dict[int, _Component]:
    count = 1 if mode == "L" else 3
    if (
        len(payload) != 6 + 3 * count
        or payload[0] != 8
        or payload[5] != count
        or (int.from_bytes(payload[3:5]), int.from_bytes(payload[1:3])) != size
    ):
        raise ValueError("PDF scan JPEG frame does not match the page.")
    components: dict[int, _Component] = {}
    for offset in range(6, len(payload), 3):
        identity, sampling, quantizer = payload[offset : offset + 3]
        horizontal, vertical = sampling >> 4, sampling & 15
        if (
            identity in components
            or not (1 <= horizontal <= 4 and 1 <= vertical <= 4)
            or quantizer > 3
        ):
            raise ValueError("Unsupported PDF scan JPEG sampling.")
        components[identity] = _Component(horizontal, vertical, quantizer)
    return components


def _scan_tables(
    payload: bytes,
    components: dict[int, _Component],
    quantizers: set[int],
    tables: dict[int, _Huffman],
) -> list[tuple[_Huffman, _Huffman]]:
    count = len(components)
    if (
        count == 0
        or len(payload) != 4 + 2 * count
        or payload[0] != count
        or payload[-3:] != b"\0\x3f\0"
    ):
        raise ValueError("Unsupported PDF scan JPEG scan header.")
    blocks: list[tuple[_Huffman, _Huffman]] = []
    seen: set[int] = set()
    for offset in range(1, 1 + 2 * count, 2):
        identity, selectors = payload[offset : offset + 2]
        component = components.get(identity)
        dc = tables.get(selectors >> 4)
        ac = tables.get(16 | (selectors & 15))
        if (
            component is None
            or identity in seen
            or component.quantizer not in quantizers
            or dc is None
            or ac is None
        ):
            raise ValueError("Unknown PDF scan JPEG component or coding table.")
        seen.add(identity)
        copies = component.horizontal * component.vertical if count != 1 else 1
        blocks.extend([(dc, ac)] * copies)
    if len(blocks) > 10:
        raise ValueError("Unsupported PDF scan JPEG block count.")
    return blocks


def _entropy_intervals(data: bytes, start: int) -> Iterator[tuple[bytes, int]]:
    search = start
    while (position := data.find(b"\xff", search)) != -1:
        marker_position = position + 1
        while marker_position < len(data) and data[marker_position] == 255:
            marker_position += 1
        if marker_position == len(data):
            break
        marker = data[marker_position]
        search = marker_position + 1
        if marker == 0 and marker_position == position + 1:
            continue
        if marker not in range(0xD0, 0xDA) or marker == 0xD8:
            raise ValueError("Unexpected PDF scan JPEG entropy marker.")
        yield data[start:position].replace(b"\xff\0", b"\xff"), marker
        if marker == 0xD9:
            if search != len(data):
                raise ValueError("Trailing bytes after PDF scan JPEG.")
            return
        start = search
    raise ValueError("Missing end of PDF scan JPEG.")


def _verify_block(bits: _ScanBits, dc: _Huffman, ac: _Huffman) -> None:
    bits.skip(dc.read(bits))
    coefficient = 1
    while coefficient < 64:
        symbol = ac.read(bits)
        if symbol == 0:
            return
        coefficient += (symbol >> 4) + 1
        if coefficient > 64:
            raise ValueError("Invalid PDF scan JPEG coefficient count.")
        bits.skip(symbol & 15)


def _check_entropy(
    data: bytes,
    start: int,
    total: int,
    restart: int,
    blocks: list[tuple[_Huffman, _Huffman]],
) -> None:
    remaining = total
    expected_marker = 0
    for entropy, marker in _entropy_intervals(data, start):
        units = min(restart or total, remaining)
        remaining -= units
        if units == 0 or marker != (0xD0 + expected_marker if remaining else 0xD9):
            raise ValueError("Invalid PDF scan JPEG restart or end marker.")
        bits = _ScanBits(entropy)
        for _ in range(units):
            for dc, ac in blocks:
                _verify_block(bits, dc, ac)
        bits.check_padding()
        expected_marker = (expected_marker + 1) % 8


def _validate_baseline(data: bytes, size: tuple[int, int], mode: str) -> None:
    width, height = size
    if (
        len(data) > MAX_IMAGE_BYTES
        or not data.startswith(b"\xff\xd8")
        or not (0 < width <= MAX_IMAGE_SIDE and 0 < height <= MAX_IMAGE_SIDE)
        or width * height > MAX_IMAGE_PIXELS
        or mode not in ("L", "RGB")
    ):
        raise ValueError("Invalid PDF scan JPEG snapshot.")
    offset = 2
    quantizers: set[int] = set()
    tables: dict[int, _Huffman] = {}
    components: dict[int, _Component] = {}
    restart: int | None = None
    while offset < len(data):
        marker, payload, end = _header_segment(data, offset)
        if marker == 0xE0 and offset == 2:
            _check_jfif(payload)
        elif marker == 0xDB:
            _quantizers(payload, quantizers)
        elif marker == 0xC4:
            _huffman_tables(payload, tables)
        elif marker == 0xC0 and not components:
            components = _frame(payload, size, mode)
        elif marker == 0xDD and restart is None and len(payload) == 2:
            restart = int.from_bytes(payload)
        elif marker == 0xDA:
            blocks = _scan_tables(payload, components, quantizers, tables)
            interleaved = len(components) != 1
            x, y = 1, 1
            if interleaved:
                x = max(part.horizontal for part in components.values())
                y = max(part.vertical for part in components.values())
            units_x = (width + 8 * x - 1) // (8 * x)
            units_y = (height + 8 * y - 1) // (8 * y)
            total = units_x * units_y
            _check_entropy(data, end, total, restart or 0, blocks)
            return
        else:
            raise ValueError("Unexpected PDF scan JPEG header sequence.")
        offset = end
    raise ValueError("Missing PDF scan JPEG raster.")


def decode_pdf_scan(data: bytes) -> bytes:
    """Allow only the checked baseline raster into the pixel decoder."""
    from allonym.pdf_scan_profile import extract_scan_jpeg

    if version("Pillow") != "13.0.0":
        raise ValueError("Unpinned PDF scan decoder.")
    image = extract_scan_jpeg(data)
    size = (image.width, image.height)
    _validate_baseline(image.jpeg, size, image.mode)
    png = normalize(image.jpeg, "JPEG", size, expected_mode=image.mode)
    if not 0 < len(png) <= _MAX_PNG_BYTES:
        raise ValueError("PDF scan preview exceeds the output limit.")
    return png


def main() -> int:
    sys.addaudithook(_deny_network)
    try:
        data = sys.stdin.buffer.read(MAX_IMAGE_BYTES + 1)
        if not 0 < len(data) <= MAX_IMAGE_BYTES:
            return 3
        sys.stdout.buffer.write(decode_pdf_scan(data))
    except Exception:  # noqa: BLE001 - Private worker does not relay diagnostics.
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
