"""Local OCR preview and explicit review before text preparation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory

from allonym.exceptions import ConfigurationError
from allonym.image_intake import (
    ImageFormat,
    ImageInputError,
    ImageIntake,
    read_image_input,
)
from allonym.local_ocr_temp import OCRTempError, require_local_ocr_temp
from allonym.local_worker import LocalWorkerError, run_local_worker

_MAX_PNG = 40 * 1024 * 1024
_MAX_TSV = 4 * 1024 * 1024
_MAX_TRANSCRIPT = 524_288
_OCR_WORKSPACE_BYTES = 128 * 1024 * 1024
_OCR_WORKSPACE_ERROR = "Local OCR workspace exceeds the byte limit."
_MIN_CONFIDENCE = Decimal(70)
_SHA256 = re.compile(r"[0-9a-f]{64}")
_TSV_FIELDS = (
    "level",
    "page_num",
    "block_num",
    "par_num",
    "line_num",
    "word_num",
    "left",
    "top",
    "width",
    "height",
    "conf",
    "text",
)


@dataclass(frozen=True, repr=False)
class ImageOCRConfig:
    """Trusted local executable and language files, pinned for this installation."""

    executable: Path
    tessdata: Path
    executable_sha256: str
    eng_sha256: str
    rus_sha256: str

    def __post_init__(self) -> None:
        if (
            not all(path.is_absolute() for path in (self.executable, self.tessdata))
            or any(
                path.as_posix().startswith("//")
                for path in (self.executable, self.tessdata)
            )
            or not all(
                _SHA256.fullmatch(value)
                for value in (self.executable_sha256, self.eng_sha256, self.rus_sha256)
            )
            or (sys.platform == "win32" and self.executable.suffix.lower() != ".exe")
        ):
            raise ConfigurationError("Invalid local OCR configuration.")


@dataclass(frozen=True)
class ImageReview:
    """Sensitive in-memory material for the trusted local reviewer."""

    png: bytes = field(repr=False)
    transcript: str = field(repr=False)


def load_ocr_config(path: Path) -> ImageOCRConfig:
    """Read the CLI's explicit configuration without echoing parser errors."""
    try:
        if path.as_posix().startswith("//") or not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            data = stream.read(16_385)
        if len(data) > 16_384:
            raise ValueError
        fields = json.loads(data)
        expected = {
            "executable",
            "tessdata",
            "executable_sha256",
            "eng_sha256",
            "rus_sha256",
        }
        if (
            not isinstance(fields, dict)
            or set(fields) != expected
            or not all(isinstance(value, str) for value in fields.values())
        ):
            raise ValueError
        return ImageOCRConfig(
            Path(fields["executable"]),
            Path(fields["tessdata"]),
            fields["executable_sha256"],
            fields["eng_sha256"],
            fields["rus_sha256"],
        )
    except (OSError, ValueError, RecursionError, ConfigurationError):
        raise ImageInputError("Invalid local OCR configuration.") from None


def _image_temp_root() -> Path:
    try:
        return require_local_ocr_temp()
    except OCRTempError as exc:
        raise ImageInputError(str(exc)) from None


def _run_worker(
    argv: list[str], data: bytes, *, timeout: float, limit: int, failure: str,
    temp_root: Path | None = None,
    workspace_limit: int | None = None,
) -> bytes:
    try:
        return run_local_worker(
            argv, data, timeout=timeout, limit=limit, failure=failure,
            workspace_prefix="allonym-image-worker-",
            temp_root=temp_root if temp_root is not None else _image_temp_root(),
            workspace_limit=workspace_limit,
        )
    except LocalWorkerError:
        raise ImageInputError(failure) from None


def _normalize(image: ImageIntake, temp_root: Path) -> bytes:
    worker = Path(__file__).with_name("_image_decode.py")
    return _run_worker(
        [
            sys.executable,
            "-I",
            "-B",
            str(worker),
            image.format.upper(),
            str(image.width),
            str(image.height),
        ],
        image.data,
        timeout=10,
        limit=_MAX_PNG,
        failure="Image decoding failed.",
        temp_root=temp_root,
    )


def _read_pinned(path: Path, expected: str, limit: int) -> bytes:
    try:
        if not path.is_file():
            raise OSError
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
    except OSError:
        raise ImageInputError("Pinned OCR component is unavailable.") from None
    if not data or len(data) > limit or hashlib.sha256(data).hexdigest() != expected:
        raise ImageInputError("Pinned OCR component could not be verified.")
    return data


def _tesseract(
    png: bytes, config: ImageOCRConfig, temp_root: Path | None = None,
    *, workspace_limit: int | None = None,
) -> bytes:
    temp_root = temp_root if temp_root is not None else _image_temp_root()
    _read_pinned(config.executable, config.executable_sha256, 64 * 1024 * 1024)
    if workspace_limit is not None and len(png) > workspace_limit:
        raise ImageInputError(_OCR_WORKSPACE_ERROR)
    try:
        with TemporaryDirectory(prefix="allonym-models-", dir=temp_root) as work:
            for language, digest in (
                ("eng", config.eng_sha256),
                ("rus", config.rus_sha256),
            ):
                name = f"{language}.traineddata"
                data = _read_pinned(config.tessdata / name, digest, 32 * 1024 * 1024)
                if workspace_limit is not None:
                    workspace_limit -= len(data)
                    if len(png) > workspace_limit:
                        raise ImageInputError(_OCR_WORKSPACE_ERROR)
                (Path(work) / name).write_bytes(data)
                del data
            return _run_worker(
                [
                    str(config.executable),
                    "stdin",
                    "stdout",
                    "--tessdata-dir",
                    work,
                    "-l",
                    "eng+rus",
                    "--oem",
                    "1",
                    "--psm",
                    "6",
                    "-c",
                    "tessedit_create_tsv=1",
                    "-c",
                    "tessedit_create_txt=0",
                ],
                png,
                timeout=15,
                limit=_MAX_TSV,
                failure="Local OCR failed.",
                temp_root=temp_root,
                workspace_limit=workspace_limit,
            )
    except OSError:
        raise ImageInputError("Local OCR workspace is unavailable.") from None


def _transcript(
    tsv: bytes,
    *,
    raster_size: tuple[int, int] | None = None,
    byte_limit: int = _MAX_TRANSCRIPT,
) -> str:
    lines: dict[tuple[int, ...], list[str]] = {}
    previous_line: tuple[int, ...] = ()
    try:
        rows = csv.reader(
            io.StringIO(tsv.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE
        )
        if tuple(next(rows)) != _TSV_FIELDS:
            raise ValueError
        for row in rows:
            if len(row) != len(_TSV_FIELDS) or row[0] not in ("1", "2", "3", "4", "5"):
                raise ValueError
            if row[0] != "5":
                if raster_size is not None and (row[1] != "1" or row[-1]):
                    raise ValueError
                continue
            word = row[-1].strip()
            confidence = Decimal(row[-2])
            if not word or not confidence.is_finite() or not 0 <= confidence <= 100:
                raise ValueError
            if confidence < _MIN_CONFIDENCE:
                raise ImageInputError("OCR contains uncertain text.")
            if any(not char.isprintable() for char in word):
                raise ValueError
            line = tuple(int(value) for value in row[1:5])
            if raster_size is not None:
                _check_scan_word(row, line, raster_size)
                ordinal = int(row[5])
                if line < previous_line or ordinal != len(lines.get(line, ())) + 1:
                    raise ValueError
                previous_line = line
            lines.setdefault(line, []).append(word)
    except (ValueError, StopIteration, InvalidOperation, csv.Error):
        raise ImageInputError("Local OCR returned invalid output.") from None

    text = "\n".join(" ".join(words) for words in lines.values())
    if not text or len(text.encode("utf-8")) > byte_limit:
        raise ImageInputError("OCR transcript is empty or exceeds the text limit.")
    return text


def _check_scan_word(
    row: list[str], line: tuple[int, ...], raster_size: tuple[int, int],
) -> None:
    page, block, paragraph, line_number = line
    word, left, top, width, height = (int(value) for value in row[5:10])
    image_width, image_height = raster_size
    if (
        page != 1
        or min(block, paragraph, line_number, word, width, height) < 1
        or not 0 <= left < left + width <= image_width
        or not 0 <= top < top + height <= image_height
    ):
        raise ImageInputError("OCR contains an invalid word location.")


def review_image(
    path: Path,
    config: ImageOCRConfig,
    review: Callable[[ImageReview], bool],
    *,
    declared_format: ImageFormat | None = None,
) -> str:
    temp_root = _image_temp_root()
    snapshot = read_image_input(path, declared_format=declared_format)
    png = _normalize(snapshot, temp_root)
    text = _transcript(_tesseract(png, config, temp_root))
    try:
        confirmed = review(ImageReview(png, text))
    except Exception:
        raise ImageInputError("Local image review failed.") from None
    if confirmed is not True:
        raise ImageInputError("Local image review was not confirmed.")
    if read_image_input(path, declared_format=declared_format) != snapshot:
        raise ImageInputError("Image input changed during review.")
    return text
