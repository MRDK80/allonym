"""Local DOCX input and independently verified output for ADR-595."""

from __future__ import annotations

import hashlib
from pathlib import Path

from allonym.docx_package import (
    MAX_DOCX_BYTES,
    DocxPackageError,
    read_docx_parts,
    write_docx_parts,
)
from allonym.docx_xml import (
    DocxXmlError,
    read_docx_xml,
    validate_docx_paragraphs,
    write_docx_xml,
)
from allonym.local_document import read_local_document


class DocxError(ValueError):
    """DOCX profile refusal with a fixed, content-free message."""


DOCX_ARTIFACT_NAME = "protected.docx"
MAX_DOCX_TEXT_BYTES = 524_288


def is_local_docx_output(path: Path) -> bool:
    return path.suffix.lower() == ".docx" and not path.as_posix().startswith("//")


def read_docx_text(path: Path) -> str:
    """Return exact decoded paragraphs joined by LF, without office automation."""
    try:
        data = read_local_document(path, MAX_DOCX_BYTES, "DOCX", DocxError)
        parts = read_docx_parts(data)
        return "\n".join(read_docx_xml(parts))
    except (DocxPackageError, DocxXmlError) as exc:
        raise DocxError(str(exc)) from None


def read_docx_response_text(path: Path) -> str:
    """Read the exact UTF-8 prompt projection from a local response file."""
    try:
        data = read_local_document(path, MAX_DOCX_TEXT_BYTES, "DOCX", DocxError)
        return data.decode("utf-8")
    except UnicodeError:
        raise DocxError("DOCX response text must use UTF-8.") from None


def _paragraphs(text: str) -> list[str]:
    # The character check bounds both UTF-8 encoding and paragraph splitting.
    if len(text) > MAX_DOCX_TEXT_BYTES:
        raise DocxError("DOCX text exceeds the byte limit.")
    values = text.split("\n", 2_000)
    try:
        validate_docx_paragraphs(values)
    except DocxXmlError as exc:
        raise DocxError(str(exc)) from None
    return values


def docx_text_sha256(text: str) -> str:
    """Bind the unambiguous LF-delimited paragraph projection to a signed route."""
    _paragraphs(text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verified_docx_bytes(text: str) -> bytes:
    """Rebuild a fresh package and independently reparse its exact output bytes."""
    values = _paragraphs(text)
    try:
        payload = write_docx_parts(write_docx_xml(values))
        reparsed = read_docx_xml(read_docx_parts(payload))
    except (DocxPackageError, DocxXmlError) as exc:
        raise DocxError(str(exc)) from None
    if reparsed != values:
        raise DocxError("DOCX output did not preserve the checked paragraphs.")
    return payload
