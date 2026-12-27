"""Resolve a local workspace before OCR can create any temporary files."""

from __future__ import annotations

import os
import re
import sys
import tempfile
from pathlib import Path

from allonym.local_document import is_local_document_path

_TEMP_VARIABLES = ("TMPDIR", "TEMP", "TMP")
_LOCAL_LINUX_FILESYSTEMS = frozenset({
    "ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs",
    "tmpfs", "ramfs", "overlay", "ntfs", "ntfs3", "vfat", "exfat",
})
_MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")


class OCRTempError(ValueError):
    """The OCR temporary directory could not be verified as local."""


def _linux_mount_is_local(path: Path, mountinfo: str) -> bool:
    nearest_depth = -1
    nearest_is_local = False
    for line in mountinfo.splitlines():
        details, description = line.split(" - ", 1)
        mountpoint = details.split()[4]
        mount = Path(_MOUNT_ESCAPE.sub(
            lambda match: chr(int(match.group(1), 8)), mountpoint,
        ))
        if not path.is_relative_to(mount):
            continue
        filesystem = description.split()[0]
        depth = len(mount.parts)
        local = filesystem in _LOCAL_LINUX_FILESYSTEMS
        if depth > nearest_depth:
            nearest_depth, nearest_is_local = depth, local
        elif depth == nearest_depth:
            nearest_is_local &= local
    return nearest_is_local


def _windows_is_local(path: Path, *, resolved: bool) -> bool:
    if sys.platform == "win32":
        from ctypes import WinDLL, create_unicode_buffer
        from ctypes.wintypes import BOOL, DWORD, LPCWSTR, LPWSTR, UINT

        kernel = WinDLL("kernel32", use_last_error=True)
        drive_type = kernel.GetDriveTypeW
        drive_type.argtypes = [LPCWSTR]
        drive_type.restype = UINT
        if not resolved:
            return bool(drive_type(path.anchor) in (2, 3, 6))

        volume_name = create_unicode_buffer(32768)
        volume_path = kernel.GetVolumePathNameW
        volume_path.argtypes = [LPCWSTR, LPWSTR, DWORD]
        volume_path.restype = BOOL
        return bool(
            volume_path(str(path), volume_name, len(volume_name))
            and drive_type(volume_name.value) in (2, 3, 6)
        )
    return False


def _location_is_local(path: Path, *, resolved: bool) -> bool:
    if not path.is_absolute() or not is_local_document_path(path):
        return False
    if sys.platform == "win32":
        return _windows_is_local(path, resolved=resolved)
    if sys.platform == "linux":
        mountinfo = Path("/proc/self/mountinfo").read_text(
            encoding="utf-8", errors="surrogateescape",
        )
        return _linux_mount_is_local(Path(os.path.normpath(path)), mountinfo)
    return False


def _checked_root(path: Path) -> Path:
    if not _location_is_local(path, resolved=False):
        raise OCRTempError()
    resolved = path.resolve(strict=True)
    if not _location_is_local(resolved, resolved=True) or not resolved.is_dir():
        raise OCRTempError()
    return resolved


def _defaults() -> tuple[Path, ...]:
    if sys.platform == "win32":
        return (
            Path.home() / "AppData" / "Local" / "Temp",
            Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Temp",
            Path(r"C:\TEMP"),
            Path(r"C:\TMP"),
        )
    return Path("/tmp"), Path("/var/tmp"), Path("/usr/tmp")


def require_local_ocr_temp() -> Path:
    """Return a checked OCR root without tempfile's default write probe."""
    try:
        # A cached root is still used by tempfile elsewhere. Refuse any
        # explicit network override even when another override takes precedence.
        roots: dict[str, Path] = {}
        for variable in _TEMP_VARIABLES:
            value = os.environ.get(variable)
            if value and value not in roots:
                roots[value] = _checked_root(Path(value))
        if tempfile.tempdir is not None:
            cached = os.fsdecode(tempfile.tempdir)
            return roots[cached] if cached in roots else _checked_root(Path(cached))
        if roots:
            return next(iter(roots.values()))
        for candidate in _defaults():
            try:
                return _checked_root(candidate)
            except FileNotFoundError:
                continue
    except (OSError, ValueError, RuntimeError, IndexError):
        pass
    raise OCRTempError("OCR requires a verified local temporary directory.") from None
