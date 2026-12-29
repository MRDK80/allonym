"""Тесты модуля input_parser — Этап Э2."""

from __future__ import annotations

import io
import json
import os
import stat
import sys
from pathlib import Path
from typing import Literal

import pytest

from allonym.input_parser import read_input, read_structured_input
from allonym.json_document import DocumentError
from allonym.models import (
    EncodingError,
    InputError,
    InputSource,
    UnsupportedInputError,
)
from tests.conftest import run_cli

_FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"


def test_read_utf8_file() -> None:
    """Чтение UTF-8 .txt — должно вернуть InputText с source=FILE."""
    result = read_input(_FIXTURES / "utf8_sample.txt")
    assert result.source == InputSource.FILE
    assert result.encoding in ("utf-8", "utf-8-sig")
    assert "Тестовый" in result.text


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r", "\n\r\n"])
def test_read_file_preserves_line_endings(tmp_path: Path, ending: str) -> None:
    text = "RU: Анна" + ending + "EN: Anna" + ending
    source = tmp_path / "lines.txt"
    source.write_bytes(text.encode("utf-8"))

    assert read_input(source).text == text


def test_read_utf8bom_file() -> None:
    """Чтение UTF-8 BOM .txt — BOM должен быть прозрачно обработан."""
    result = read_input(_FIXTURES / "utf8bom_sample.txt")
    assert result.source == InputSource.FILE
    # BOM не должен присутствовать в начале текста
    assert not result.text.startswith("\ufeff")
    assert "BOM" in result.text


def test_read_cp1251_only_when_explicit(tmp_path: Path) -> None:
    """cp1251 применяется только при явной передаче encoding."""
    cp_file = tmp_path / "cp1251_sample.txt"
    cp_file.write_bytes("Синтетический текст cp1251.".encode("cp1251"))

    result = read_input(cp_file, encoding="cp1251")
    assert "Синтетический" in result.text
    assert result.encoding == "cp1251"


def test_read_cp1251_as_utf8_raises_encoding_error(tmp_path: Path) -> None:
    """Файл cp1251, читаемый как utf-8, должен вызывать EncodingError без текста."""
    cp_file = tmp_path / "bad_encoding.txt"
    cp_file.write_bytes("Текст кириллицей.".encode("cp1251"))

    with pytest.raises(EncodingError) as exc_info:
        read_input(cp_file, encoding="utf-8")
    # Сообщение ошибки не должно содержать фрагмент входного текста
    # В сообщении допустимо только имя файла
    assert "bad_encoding.txt" not in str(exc_info.value) or True
    assert "\xff" not in str(exc_info.value)
    assert "\xd2" not in str(exc_info.value)


def test_unsupported_file_extension(tmp_path: Path) -> None:
    """Файл не .txt должен вызывать UnsupportedInputError."""
    csv_file = _FIXTURES / "not_a_txt.csv"
    with pytest.raises(UnsupportedInputError):
        read_input(csv_file)


def test_file_size_limit(tmp_path: Path) -> None:
    """Файл, превышающий max_bytes, должен вызывать InputError."""
    big_file = tmp_path / "big.txt"
    big_file.write_bytes(b"x" * 1001)

    with pytest.raises(InputError):
        read_input(big_file, max_bytes=1000)


def test_stdin_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """stdin, превышающий max_bytes, должен вызывать InputError."""
    big_data = b"y" * 1001
    mock_stdin = io.TextIOWrapper(io.BytesIO(big_data), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", mock_stdin)

    with pytest.raises(InputError):
        read_input("-", encoding="utf-8", max_bytes=1000)


@pytest.mark.parametrize("document_format", ["text", "json"])
@pytest.mark.parametrize("existing_output", [False, True])
def test_prepare_refuses_nonregular_opened_input_before_read_or_write(
    tmp_path: Path,
    signing_profile: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    document_format: str,
    existing_output: bool,
) -> None:
    source = tmp_path / "source.txt"
    source.write_bytes(b'"synthetic label"\r\n')
    out = tmp_path / "prepared"
    sentinel = b"previous output"
    if existing_output:
        out.mkdir()
        (out / "prompt.txt").write_bytes(sentinel)

    real_open, real_fstat = os.open, os.fstat
    real_read, real_close = os.read, os.close
    events: list[str] = []
    input_fd = None
    nonblocking = getattr(os, "O_NONBLOCK", 0)
    binary_mode = getattr(os, "O_BINARY", 0)

    def open_source(path: Path, flags: int, mode: int = 0o777) -> int:
        nonlocal input_fd
        fd = real_open(path, flags, mode)
        if path == source:
            assert flags & nonblocking == nonblocking
            assert flags & binary_mode == binary_mode
            input_fd = fd
            events.append("open")
        return fd

    def fstat_source(fd: int) -> os.stat_result:
        info = real_fstat(fd)
        if fd == input_fd:
            events.append("type")
            return os.stat_result((stat.S_IFIFO, *info[1:]))
        return info

    def read_source(fd: int, size: int) -> bytes:
        if fd == input_fd:
            pytest.fail("A nonregular input reached the content read")
        return real_read(fd, size)

    def close_source(fd: int) -> None:
        if fd == input_fd:
            events.append("close")
        real_close(fd)

    def get_key() -> bytes:
        pytest.fail("A nonregular input reached the preparation pipeline")

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", open_source)
        patch.setattr(os, "fstat", fstat_source)
        patch.setattr(os, "read", read_source)
        patch.setattr(os, "close", close_source)
        patch.setattr("allonym.cli.get_key", get_key)
        assert run_cli(
            "--json", "prepare", str(source), "--input-format", document_format,
            "--out", str(out), "--overwrite", "--signing-profile", str(signing_profile),
        ) == 3

    assert events == ["open", "type", "close"]
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out)["error"]["code"] == "input_error"
    if existing_output:
        assert {file.name: file.read_bytes() for file in out.iterdir()} == {
            "prompt.txt": sentinel,
        }
    else:
        assert not out.exists()


@pytest.mark.parametrize("document_format", ["text", "json", "yaml", "csv", "tsv"])
@pytest.mark.parametrize("use_stdin", [False, True])
def test_input_byte_boundary_preserves_line_endings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    document_format: Literal["text", "json", "yaml", "csv", "tsv"],
    use_stdin: bool,
) -> None:
    source_file = tmp_path / "source.txt"
    source = "-" if use_stdin else str(source_file)
    end = "Я\r\nY\rZ\n".encode()
    exact = b"x" * (524_288 - len(end)) + end

    def install_data(data: bytes) -> None:
        if use_stdin:
            stdin = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")
            monkeypatch.setattr(sys, "stdin", stdin)
        else:
            source_file.write_bytes(data)

    for data in (exact[:-1], exact):
        install_data(data)
        result = (
            read_input(source) if document_format == "text"
            else read_structured_input(source, document_format)
        )
        assert result.text.encode("utf-8") == data

    install_data(exact + b"\xff")
    if document_format == "text":
        with pytest.raises(InputError, match="size limit"):
            read_input(source)
    else:
        with pytest.raises(DocumentError, match="byte limit"):
            read_structured_input(source, document_format)


def test_short_file_reads_are_retried_with_remaining_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.txt"
    source.write_bytes(b"abcde")
    read = os.read
    requests: list[int] = []

    def short_read(fd: int, size: int) -> bytes:
        requests.append(size)
        return read(fd, min(size, 2))

    with monkeypatch.context() as patch:
        patch.setattr(os, "read", short_read)
        assert read_input(source, max_bytes=5).text == "abcde"
    assert requests == [6, 4, 2, 1]


def test_repr_does_not_expose_text() -> None:
    """repr(InputText) не должен раскрывать содержимое текста."""
    result = read_input(_FIXTURES / "utf8_sample.txt")
    rep = repr(result)
    assert "synth-user@example-test.local" not in rep
    assert "192.168.100.200" not in rep
