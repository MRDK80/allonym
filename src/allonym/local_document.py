"""Bounded reads of local regular documents."""

import os
import stat
from pathlib import Path


def read_local_document(
    path: Path, limit: int, label: str, error: type[ValueError],
) -> bytes:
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
            with os.fdopen(fd, "rb", closefd=False) as stream:
                data = stream.read(limit + 1)
        finally:
            os.close(fd)
    except error:
        raise
    except (OSError, ValueError):
        raise error(f"Could not read {label} input.") from None
    if len(data) > limit:
        raise error(f"{label} input exceeds the byte limit.")
    return data
