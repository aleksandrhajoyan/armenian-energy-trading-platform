"""Local Windows checks shared by the two offline operator commands."""

import ctypes
import os
import re
import stat
import sys
from pathlib import Path, PureWindowsPath


def _plain_name(name: str) -> bool:
    return (
        bool(name)
        and not name.endswith((" ", "."))
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        and not PureWindowsPath(name).is_reserved()
    )


def _local_volume(drive: str, *, platform: str | None = None) -> bool:
    # Inspect the DOS device mapping before any filesystem probe, including resolve().
    if platform is None:
        platform = sys.platform
    if platform != "win32" or not re.fullmatch(r"[a-zA-Z]:", drive):
        return False
    device = ctypes.create_unicode_buffer(1024)
    return bool(
        ctypes.windll.kernel32.QueryDosDeviceW(drive, device, len(device))
        and re.fullmatch(r"\\Device\\HarddiskVolume[0-9]+", device.value)
    )


def _unredirected(path: Path) -> os.stat_result:
    # lstat can follow non-name-surrogate reparse points on Windows.
    attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    if attributes == -1 or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Expected a local path without redirection")
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Redirected paths are unsupported")
    return info
