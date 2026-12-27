"""Bounded input and output for a trusted local document worker."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic, sleep
from typing import IO


class LocalWorkerError(Exception):
    """The local worker failed, timed out, or exceeded its output budget."""


if sys.platform == "win32":

    def _read_available(output: IO[bytes], limit: int) -> bytes | None:
        from ctypes import WinDLL, byref, get_last_error
        from ctypes.wintypes import BOOL, DWORD, HANDLE, LPDWORD, LPVOID
        from msvcrt import get_osfhandle

        peek = WinDLL("kernel32", use_last_error=True).PeekNamedPipe
        peek.argtypes = [HANDLE, LPVOID, DWORD, LPDWORD, LPDWORD, LPDWORD]
        peek.restype = BOOL
        ready = DWORD()
        if not peek(get_osfhandle(output.fileno()), None, 0, None, byref(ready), None):
            if get_last_error() in (109, 233):  # Broken or disconnected pipe.
                return b""
            raise OSError("Could not read the image worker pipe.")
        return output.read(min(limit, ready.value)) if ready.value else None

else:

    def _read_available(output: IO[bytes], limit: int) -> bytes | None:
        return os.read(output.fileno(), limit)


def _stop_worker(process: subprocess.Popen[bytes]) -> None:
    try:
        if sys.platform != "win32":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass
    process.wait()


def _collect_output(
    output: IO[bytes], *, deadline: float, limit: int, failure: str
) -> bytes:
    if sys.platform != "win32":
        os.set_blocking(output.fileno(), False)
    result = bytearray()
    while monotonic() < deadline:
        length = min(65_536, limit + 1 - len(result))
        try:
            chunk = _read_available(output, length)
        except BlockingIOError:
            chunk = None
        if chunk is None:
            sleep(0.01)
            continue
        if not chunk:
            return bytes(result)
        result.extend(chunk)
        if len(result) > limit:
            break
    raise LocalWorkerError(failure)


def run_local_worker(
    argv: list[str],
    data: bytes,
    *,
    timeout: float,
    limit: int,
    failure: str,
    workspace_prefix: str,
    temp_root: Path | None = None,
) -> bytes:
    """Bound output and wall time, including a pipe left open after worker exit."""
    try:
        # A delete-on-close input file prevents producer/consumer pipe deadlock.
        with (
            TemporaryFile(dir=temp_root) as input_file,
            TemporaryDirectory(prefix=workspace_prefix, dir=temp_root) as cwd,
        ):
            env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
            if temp_root is not None:
                env.update(TMPDIR=cwd, TEMP=cwd, TMP=cwd)
            input_file.write(data)
            input_file.seek(0)
            with subprocess.Popen(
                argv,
                stdin=input_file,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
                cwd=cwd,
                start_new_session=os.name == "posix",
                env=env,
            ) as process:
                output = process.stdout
                assert output is not None
                deadline = monotonic() + timeout
                try:
                    result = _collect_output(
                        output, deadline=deadline, limit=limit, failure=failure
                    )
                    code = process.wait(timeout=max(0, deadline - monotonic()))
                except subprocess.TimeoutExpired:
                    _stop_worker(process)
                    raise LocalWorkerError(failure) from None
                except BaseException:
                    _stop_worker(process)
                    raise
                if code or not result:
                    raise LocalWorkerError(failure)
    except OSError:
        raise LocalWorkerError(failure) from None
    return result
