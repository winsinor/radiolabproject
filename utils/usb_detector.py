"""
usb_detector.py — detects removable USB drives on Windows.

Returns a list of DriveInfo(letter, label, free_gb, total_gb).
Falls back gracefully on non-Windows systems (useful for development).
"""

import ctypes
import logging
import os
import shutil
import string
from dataclasses import dataclass
from typing import List

logger = logging.getLogger("hmi.usb_detector")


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


def get_removable_drives() -> List[DriveInfo]:
    """Return a list of currently connected removable drives."""
    drives: List[DriveInfo] = []

    if os.name != "nt":
        # Non-Windows: return dummy entries for development/testing
        logger.debug("Non-Windows system — USB detection not available")
        return drives

    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    except Exception as exc:
        logger.error("GetLogicalDrives failed: %s", exc)
        return drives

    DRIVE_REMOVABLE = 2  # Windows constant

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

        if drive_type != DRIVE_REMOVABLE:
            continue

        # Get volume label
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

        # Get disk usage
        try:
            usage = shutil.disk_usage(drive)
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
        logger.debug("Detected removable drive: %s (%s)", drive, label)

    return drives
