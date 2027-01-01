"""Canonical local XLSX projection and verification for ADR-599 and ADR-723."""

import hashlib
import json
from pathlib import Path

from allonym.local_document import is_local_document_path, read_local_document
from allonym.xlsx_package import (
    MAX_XLSX_BYTES,
    MAX_XLSX_SHEETS,
    XlsxPackageError,
    read_xlsx_parts,
    write_xlsx_parts,
)
from allonym.xlsx_xml import (
    XlsxXmlError,
    read_xlsx_xml,
    split_xlsx_position,
    validate_xlsx_cells,
    write_xlsx_xml,
)

XLSX_ARTIFACT_NAME = "protected.xlsx"
MAX_XLSX_PROJECTION_BYTES = 1024 * 1024
MAX_XLSX_TEXT_BYTES = 512 * 1024


class XlsxError(ValueError):
    """XLSX profile refusal with a fixed, content-free message."""


def is_local_xlsx_path(path: Path) -> bool:
    return is_local_document_path(path)


def is_local_xlsx_output(path: Path) -> bool:
    return path.suffix.lower() == ".xlsx" and is_local_xlsx_path(path)


def _check_json_size(text: str) -> None:
    try:
        if (
            len(text) > MAX_XLSX_PROJECTION_BYTES
            or len(text.encode("utf-8")) > MAX_XLSX_PROJECTION_BYTES
        ):
            raise XlsxError("XLSX JSON exceeds the byte limit.")
    except UnicodeError:
        raise XlsxError("XLSX JSON must use UTF-8.") from None


def parse_xlsx_projection(text: str) -> list[tuple[str, str]]:
    """Read ordered legacy pairs or multi-sheet triples into exact cell identities."""
    _check_json_size(text)
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError):
        raise XlsxError("Invalid XLSX JSON.") from None
    if not isinstance(raw, list):
        raise XlsxError("Invalid XLSX cell records.")
    cells: list[tuple[str, str]] = []
    for item in raw:
        if not isinstance(item, list):
            raise XlsxError("Invalid XLSX cell record.")
        if len(item) == 2:
            address, value = item
            if (
                isinstance(address, str) and "!" not in address
                and isinstance(value, str)
            ):
                cells.append((address, value))
                continue
        if len(item) == 3:
            ordinal, address, value = item
            if (
                type(ordinal) is int and 1 <= ordinal <= MAX_XLSX_SHEETS
                and isinstance(address, str) and "!" not in address
                and isinstance(value, str)
            ):
                cells.append((f"Sheet{ordinal}!{address}", value))
                continue
        raise XlsxError("Invalid XLSX cell record.")
    _validate_cells(cells)
    return cells


def _validate_cells(cells: list[tuple[str, str]]) -> None:
    try:
        validate_xlsx_cells(cells)
    except (XlsxXmlError, UnicodeError):
        raise XlsxError("Cell values do not match the XLSX profile.") from None


def is_multi_sheet_projection(cells: list[tuple[str, str]]) -> bool:
    """Distinguish validated multi-sheet records from the original profile."""
    return "!" in cells[0][0]


def serialize_xlsx_projection(cells: list[tuple[str, str]]) -> str:
    """Emit deterministic JSON and independently check the exact projection."""
    _validate_cells(cells)
    records: list[tuple[str, str]] | list[tuple[int, str, str]] = cells
    if is_multi_sheet_projection(cells):
        records = [(*split_xlsx_position(position), value) for position, value in cells]
    result = json.dumps(records, separators=(",", ":"), ensure_ascii=False)
    if parse_xlsx_projection(result) != cells:
        raise XlsxError("XLSX JSON did not preserve the checked cells.")
    return result


def xlsx_projection_sha256(cells: list[tuple[str, str]]) -> str:
    canonical = serialize_xlsx_projection(cells)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def read_xlsx_projection(path: Path) -> str:
    """Read XLSX fully before returning its canonical cell records."""
    if not is_local_xlsx_path(path):
        raise XlsxError("XLSX input must use a local file path.")
    data = read_local_document(path, MAX_XLSX_BYTES, "XLSX", XlsxError)
    try:
        cells = read_xlsx_xml(read_xlsx_parts(data))
    except (XlsxPackageError, XlsxXmlError):
        raise XlsxError("Workbook does not match the XLSX profile.") from None
    return serialize_xlsx_projection(cells)


def read_xlsx_response(path: Path) -> str:
    """Read a local protected JSON response."""
    if not is_local_xlsx_path(path):
        raise XlsxError("XLSX response must use a local file path.")
    try:
        return read_local_document(
            path, MAX_XLSX_PROJECTION_BYTES, "XLSX", XlsxError
        ).decode("utf-8")
    except UnicodeError:
        raise XlsxError("XLSX JSON must use UTF-8.") from None


def verified_xlsx_bytes(projection: str) -> bytes:
    """Rebuild a fresh workbook and reparse its exact output bytes."""
    cells = parse_xlsx_projection(projection)
    try:
        payload = write_xlsx_parts(write_xlsx_xml(cells))
        reparsed = read_xlsx_xml(read_xlsx_parts(payload))
    except (XlsxPackageError, XlsxXmlError):
        raise XlsxError("Could not verify the generated XLSX.") from None
    if reparsed != cells:
        raise XlsxError("XLSX output did not preserve the checked cells.")
    return payload
