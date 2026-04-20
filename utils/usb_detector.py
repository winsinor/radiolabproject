"""
usb_detector.py — detects removable USB drives on Windows.

Returns a list of DriveInfo(letter, label, free_gb, total_gb).
Falls back gracefully on non-Windows systems (useful for development).

Detection strategy
──────────────────
GetDriveType() alone is not reliable: many modern USB 3.0 drives
(SanDisk, Kingston, etc.) report DRIVE_FIXED (3) rather than
DRIVE_REMOVABLE (2) because Windows classifies them as "fixed disk"
at the driver level even though they are hot-pluggable USB devices.

We therefore accept a drive if it is either:
  a) GetDriveType == DRIVE_REMOVABLE (classic USB sticks), or
  b) GetDriveType == DRIVE_FIXED  AND  DeviceIoControl reports
     DeviceHotplug == True via IOCTL_STORAGE_GET_HOTPLUG_INFO.
     This catches USB 3.0 drives, USB SSDs, SD-card readers, etc.
"""

import ctypes
import ctypes.wintypes
import logging
import os
import shutil
import string
from dataclasses import dataclass
from typing import List

logger = logging.getLogger("hmi.usb_detector")

# ── Windows constants ──────────────────────────────────────────────────
DRIVE_REMOVABLE          = 2
DRIVE_FIXED              = 3
IOCTL_STORAGE_GET_HOTPLUG_INFO = 0x002D0C14
FILE_SHARE_READ          = 0x00000001
FILE_SHARE_WRITE         = 0x00000002
OPEN_EXISTING            = 3


class _STORAGE_HOTPLUG_INFO(ctypes.Structure):
    _fields_ = [
        ("Size",                     ctypes.c_ulong),
        ("MediaRemovable",           ctypes.c_bool),
        ("MediaHotplug",             ctypes.c_bool),
        ("DeviceHotplug",            ctypes.c_bool),
        ("WriteCacheEnableOverride",  ctypes.c_bool),
    ]


def _is_hotplug_drive(drive: str) -> bool:
    """Return True if 'drive' (e.g. 'E:\\') is a hot-plug (USB/eSATA) device.

    Opens the volume handle with zero access so no elevation is needed.
    Returns False on any error so the caller can fall through gracefully.
    """
    try:
        # Volume path: "\\\\.\\E:"
        vol = f"\\\\.\\{drive.rstrip(chr(92))}"
        kernel32 = ctypes.windll.kernel32

        handle = kernel32.CreateFileW(
            vol,
            0,                           # dwDesiredAccess = 0 (query only)
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        invalid = ctypes.cast(ctypes.c_void_p(-1), ctypes.c_void_p).value
        if ctypes.cast(handle, ctypes.c_void_p).value == invalid:
            return False

        try:
            info = _STORAGE_HOTPLUG_INFO()
            info.Size = ctypes.sizeof(_STORAGE_HOTPLUG_INFO)
            returned  = ctypes.c_ulong(0)
            ok = kernel32.DeviceIoControl(
                handle,
                IOCTL_STORAGE_GET_HOTPLUG_INFO,
                None, 0,
                ctypes.byref(info), ctypes.sizeof(info),
                ctypes.byref(returned),
                None,
            )
            return bool(ok and info.DeviceHotplug)
        finally:
            kernel32.CloseHandle(handle)
    except Exception as exc:
        logger.debug("_is_hotplug_drive(%s) error: %s", drive, exc)
        return False


# ── Public data class ──────────────────────────────────────────────────

@dataclass
class DriveInfo:
    letter: str        # e.g. "E:\\"
    label: str         # volume label, e.g. "USB_DRIVE"
    free_gb: float
    total_gb: float

    @property
    def display_name(self) -> str:
        label = self.label or "Removable Drive"
        return f"{self.letter}  [{label}]  {self.free_gb:.1f} GB free"


# ── Main detection function ────────────────────────────────────────────

def _get_removable_drives_linux() -> "List[DriveInfo]":
    """Detect USB drives on Linux by scanning udisks2 mount points."""
    drives: List[DriveInfo] = []
    search_roots = ["/media", "/run/media"]
    seen: set = set()

    for base in search_roots:
        if not os.path.isdir(base):
            continue
        # /media/<label> or /media/<user>/<label>
        try:
            top_entries = os.scandir(base)
        except OSError:
            continue
        for top in top_entries:
            candidates = []
            if top.is_dir():
                # Could be a direct mount (e.g. /media/USBDRIVE) or a user dir
                if os.path.ismount(top.path):
                    candidates.append(top.path)
                else:
                    try:
                        for sub in os.scandir(top.path):
                            if sub.is_dir() and os.path.ismount(sub.path):
                                candidates.append(sub.path)
                    except OSError:
                        pass
            for path in candidates:
                if path in seen:
                    continue
                seen.add(path)
                label = os.path.basename(path)
                try:
                    usage = shutil.disk_usage(path)
                    free_gb  = usage.free  / (1024 ** 3)
                    total_gb = usage.total / (1024 ** 3)
                except Exception:
                    free_gb = total_gb = 0.0
                drives.append(DriveInfo(
                    letter=path + os.sep,
                    label=label,
                    free_gb=free_gb,
                    total_gb=total_gb,
                ))
                logger.debug("Detected removable drive (Linux): %s", path)
    return drives


def get_removable_drives() -> List[DriveInfo]:
    """Return a list of currently connected removable / hot-plug drives."""
    drives: List[DriveInfo] = []

    if os.name != "nt":
        return _get_removable_drives_linux()

    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    except Exception as exc:
        logger.error("GetLogicalDrives failed: %s", exc)
        return drives

    for letter in string.ascii_uppercase:
        if not (bitmask & 1):
            bitmask >>= 1
            continue
        bitmask >>= 1

        drive = f"{letter}:\\"

        try:
            drive_type = ctypes.windll.kernel32.GetDriveType(drive)
        except Exception:
            continue

        if drive_type == DRIVE_REMOVABLE:
            is_removable = True
        elif drive_type == DRIVE_FIXED:
            # Many USB 3.0 drives report as FIXED; check hot-plug flag
            is_removable = _is_hotplug_drive(drive)
        else:
            is_removable = False

        if not is_removable:
            continue

        # Volume label
        label_buf = ctypes.create_unicode_buffer(261)
        try:
            ctypes.windll.kernel32.GetVolumeInformationW(
                drive,
                label_buf,
                ctypes.sizeof(label_buf),
                None, None, None, None, 0,
            )
            label = label_buf.value or ""
        except Exception:
            label = ""

        # Disk usage
        try:
            usage    = shutil.disk_usage(drive)
            free_gb  = usage.free  / (1024 ** 3)
            total_gb = usage.total / (1024 ** 3)
        except Exception:
            free_gb = total_gb = 0.0

        drives.append(DriveInfo(
            letter=drive,
            label=label,
            free_gb=free_gb,
            total_gb=total_gb,
        ))
        logger.debug(
            "Detected removable drive: %s (%s) type=%d",
            drive, label, drive_type,
        )

    return drives
