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


def make_scan_document(
    pages: list[tuple[bytes, int, int]], *, extra_page_entry: bytes = b"",
) -> bytes:
    """Write the canonical multipage shape using synthetic inputs only."""
    numbers = list(range(3, 3 + 3 * len(pages), 3))
    kids = " ".join(f"{page} 0 R" for page in numbers)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode(),
    ]
    for number, (jpeg, width, height) in zip(numbers, pages, strict=True):
        extra = extra_page_entry if number == numbers[-1] else b""
        objects.append(
            (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] "
             f"/Resources << /XObject << /Scan {number + 2} 0 R >> >> "
             f"/Contents {number + 1} 0 R").encode() + extra + b" >>",
        )
        content = f"q\n{width} 0 0 {height} 0 0 cm\n/Scan Do\nQ".encode()
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode()
                       + content + b"\nendstream")
        image_header = (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode "
            f"/Length {len(jpeg)} >>\nstream\n"
        ).encode()
        objects.append(image_header + jpeg + b"\nendstream")
    data = bytearray(make_scan_pdf(b"fixture", 1, 1).split(b"1 0 obj", 1)[0])
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    size = len(objects) + 1
    data.extend(f"xref\n0 {size}\n0000000000 65535 f \n".encode())
    data.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets))
    data.extend(
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(),
    )
    return bytes(data)
