"""Безопасное чтение текстового входа — Этап Э2.

Поддерживаются .txt-файлы и stdin ("-").
Автоугадывание кодировок не применяется.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

from allonym.json_document import MAX_JSON_BYTES, DocumentError
from allonym.models import (
    EncodingError,
    InputError,
    InputSource,
    InputText,
    UnsupportedInputError,
)
from allonym.structured_document import StructuredFormat

# Консервативный лимит по умолчанию — 512 КБ.
# Значение также задаётся в config.example/safety.yaml (max_input_bytes).
_DEFAULT_MAX_BYTES: int = 524_288


def read_input(
    source: str | Path,
    *,
    encoding: str = "utf-8",
    max_bytes: int = _DEFAULT_MAX_BYTES,
) -> InputText:
    """Прочитать текстовый вход из файла или stdin.

    Args:
        source: Путь к .txt-файлу или "-" для чтения из stdin.
        encoding: Кодировка. Разрешены utf-8 (default), utf-8-sig, cp1251.
            cp1251 применяется ТОЛЬКО при явной передаче параметра.
        max_bytes: Максимальный размер входа в байтах.

    Returns:
        InputText с текстом, источником и использованной кодировкой.

    Raises:
        UnsupportedInputError: Файл не .txt или кодировка не поддерживается.
        EncodingError: Ошибка декодирования или пустой stdin.
        InputError: Превышен лимит размера или файл недоступен.
    """
    _validate_encoding(encoding)

    if source == "-":
        return _read_stdin(encoding=encoding, max_bytes=max_bytes)

    return _read_file(Path(source), encoding=encoding, max_bytes=max_bytes)


def read_structured_input(
    source: str | Path, document_format: StructuredFormat
) -> InputText:
    """Read a structured document without text normalization."""
    label = document_format.upper()
    path = None if source == "-" else Path(source)
    try:
        if path is None:
            raw = sys.stdin.buffer.read(MAX_JSON_BYTES + 1)
        else:
            nonregular_message = f"{label} input must be a regular file."
            if not path.is_file():
                raise InputError(nonregular_message)
            raw = _read_opened_file(path, MAX_JSON_BYTES, nonregular_message)
    except OSError:
        raise InputError(f"Could not read {label} input.") from None

    if len(raw) > MAX_JSON_BYTES:
        raise DocumentError(f"{label} input exceeds the byte limit.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise DocumentError(f"{label} input must use UTF-8.") from None
    return InputText(
        text=text,
        source=InputSource.STDIN if path is None else InputSource.FILE,
        encoding="utf-8",
        path=path,
    )


_ALLOWED_ENCODINGS = frozenset({"utf-8", "utf-8-sig", "cp1251", "windows-1251"})


def _validate_encoding(encoding: str) -> None:
    enc = encoding.lower().replace("_", "-")
    if enc not in _ALLOWED_ENCODINGS:
        raise UnsupportedInputError(
            f"Unsupported encoding: {encoding!r}. "
            f"Allowed: utf-8, utf-8-sig, cp1251."
        )


def _read_opened_file(path: Path, max_bytes: int, nonregular_message: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise InputError(nonregular_message)

        # A regular-file read can return short. Probe for EOF or one byte over
        # the limit without buffering beyond what the caller asked to read.
        data = bytearray()
        while len(data) <= max_bytes:
            block = os.read(fd, max_bytes + 1 - len(data))
            if not block:
                break
            data.extend(block)
        return bytes(data)
    finally:
        os.close(fd)


def _read_file(path: Path, *, encoding: str, max_bytes: int) -> InputText:
    if path.suffix.lower() != ".txt":
        raise UnsupportedInputError(
            f"Only .txt files are supported (got suffix {path.suffix!r})."
        )

    try:
        file_info = path.stat()
    except OSError as exc:
        raise InputError(f"Cannot access file: {path.name!r}.") from exc

    nonregular_message = "Text input must be a regular file."
    if not stat.S_ISREG(file_info.st_mode):
        raise InputError(nonregular_message)

    file_size = file_info.st_size
    if file_size > max_bytes:
        raise InputError(
            f"File {path.name!r} exceeds size limit "
            f"({file_size} > {max_bytes} bytes)."
        )

    try:
        raw = _read_opened_file(path, max_bytes, nonregular_message)
    except OSError as exc:
        raise InputError(f"Cannot read file: {path.name!r}.") from exc

    # Recheck the bytes actually read in case the file changed after stat().
    if len(raw) > max_bytes:
        raise InputError(
            f"File {path.name!r} exceeds size limit "
            f"({len(raw)} > {max_bytes} bytes)."
        )

    effective_encoding = encoding
    if encoding.lower() in ("utf-8", "utf_8") and raw.startswith(b"\xef\xbb\xbf"):
        effective_encoding = "utf-8-sig"
    try:
        text = raw.decode(effective_encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise EncodingError(
            f"Failed to decode {path.name!r} as {effective_encoding!r}."
        ) from exc
    return InputText(
        text=text,
        source=InputSource.FILE,
        encoding=effective_encoding,
        path=path,
    )


def _read_stdin(*, encoding: str, max_bytes: int) -> InputText:
    try:
        raw = sys.stdin.buffer.read(max_bytes + 1)
    except OSError as exc:
        raise InputError("Cannot read from stdin.") from exc

    if not raw:
        raise EncodingError("stdin is empty or not available.")

    if len(raw) > max_bytes:
        raise InputError(
            f"stdin input exceeds size limit ({max_bytes} bytes)."
        )

    effective_encoding = encoding
    if effective_encoding.lower() in ("utf-8", "utf_8") and raw.startswith(
        b"\xef\xbb\xbf"
    ):
        effective_encoding = "utf-8-sig"

    try:
        text = raw.decode(effective_encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise EncodingError(
            f"Failed to decode stdin as {effective_encoding!r}."
        ) from exc

    return InputText(
        text=text,
        source=InputSource.STDIN,
        encoding=effective_encoding,
        path=None,
    )
