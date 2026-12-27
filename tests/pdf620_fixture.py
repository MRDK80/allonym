"""Synthetic producer fixture for the canonical ADR-620 intake profile."""

from allonym.pdf_scan_profile import ScanMode, _scan_prefix, _scan_suffix


def make_scan_pdf(
    jpeg: bytes, width: int, height: int, mode: ScanMode = "RGB",
) -> bytes:
    """Wrap a synthetic JPEG stream in a single canonical PDF scan page."""
    prefix, offsets = _scan_prefix(width, height)
    color_space = "DeviceGray" if mode == "L" else "DeviceRGB"
    header = (
        f"/{color_space} /BitsPerComponent 8 /Filter /DCTDecode "
        f"/Length {len(jpeg)} >>\nstream\n"
    ).encode("ascii")
    image_end = len(prefix) + len(header) + len(jpeg)
    return prefix + header + jpeg + _scan_suffix(offsets, image_end)
