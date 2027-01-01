"""Bounded reads of local regular documents."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from io import BufferedReader, FileIO
from pathlib import Path


def is_local_document_path(path: Path) -> bool:
    """Reject explicit network and device paths without accessing the path."""
    namespace = path.as_posix().replace("\\", "/")
    if namespace.startswith(("//", "/??/")):
        return False
    if os.name == "nt":
        return not path.is_reserved()
    return not Path(os.path.abspath(path)).is_relative_to("/dev")


@contextmanager
def open_local_document(
    path: Path, limit: int, label: str, error: type[ValueError],
) -> Iterator[BufferedReader[FileIO]]:
    try:
        # The pre-check also rejects non-file names on platforms without O_NONBLOCK.
        if path.as_posix().startswith("//") or not path.is_file():
            raise error(f"{label} input must be a local regular file.")
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise error(f"{label} input must be a local regular file.")
            if info.st_size > limit:
                raise error(f"{label} input exceeds the byte limit.")
            with BufferedReader(FileIO(fd, "rb", closefd=False)) as stream:
                yield stream
        finally:
            os.close(fd)
    except error:
        raise
    except (OSError, ValueError):
        raise error(f"Could not read {label} input.") from None


def read_local_document(
    path: Path, limit: int, label: str, error: type[ValueError],
) -> bytes:
    with open_local_document(path, limit, label, error) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise error(f"{label} input exceeds the byte limit.")
    return data
