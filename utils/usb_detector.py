"""
usb_detector.py — detects removable USB drives on Windows and Linux.

Returns a list of DriveInfo(letter, label, free_gb, total_gb).

Windows detection strategy
──────────────────────────
Two-pass approach for maximum compatibility:

Pass 1 — PowerShell Get-Disk (Windows 8+ / Server 2012+):
  Gets drives by BusType == USB directly from the Storage subsystem.
  This is the most reliable method and catches all USB drives regardless
  of whether Windows assigned them DriveType REMOVABLE or FIXED.

Pass 2 — ctypes GetDriveType + IOCTL hotplug check (legacy fallback):
  Used when PowerShell is unavailable or returns nothing.
  Catches DRIVE_REMOVABLE drives directly, plus DRIVE_FIXED drives that
  report DeviceHotplug=True via IOCTL_STORAGE_GET_HOTPLUG_INFO.

Linux detection strategy
────────────────────────
Reads /proc/mounts and returns all filesystems mounted under /media or
/run/media (standard udisks2 mount points for USB drives).
"""

import ctypes
import ctypes.wintypes
import logging
import os
import re
import shutil
import string
import subprocess
from dataclasses import dataclass
from typing import List, Optional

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
    """Detect USB drives on Linux via /proc/mounts (udisks2 mount points)."""
    drives: List[DriveInfo] = []
    seen: set = set()
    usb_prefixes = ("/media/", "/run/media/")

    try:
        with open("/proc/mounts", "r") as f:
            lines = f.readlines()
    except OSError:
        return drives

    for line in lines:
        parts = line.split()
        if len(parts) < 2:
            continue
        mount_point = parts[1]
        # Decode octal escapes (\040 = space, etc.)
        mount_point = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), mount_point)
        if not any(mount_point.startswith(p) for p in usb_prefixes):
            continue
        if mount_point in seen:
            continue
        seen.add(mount_point)
        label = os.path.basename(mount_point)
        try:
            usage = shutil.disk_usage(mount_point)
            free_gb  = usage.free  / (1024 ** 3)
            total_gb = usage.total / (1024 ** 3)
        except Exception:
            free_gb = total_gb = 0.0
        drives.append(DriveInfo(
            letter=mount_point,
            label=label,
            free_gb=free_gb,
            total_gb=total_gb,
        ))
        logger.debug("Detected removable drive (Linux): %s", mount_point)
    return drives


def _get_usb_drive_letters_powershell() -> "List[str]":
    """Return drive letters of USB-attached volumes via PowerShell Get-Disk.

    Reliable on Windows 8+ / Server 2012+.  Returns [] on any failure so
    the ctypes fallback can take over.
    """
    cmd = [
        "powershell", "-NoProfile", "-NonInteractive", "-Command",
        "Get-Disk | Where-Object {$_.BusType -eq 'USB'} | "
        "Get-Partition | Get-Volume | "
        "Where-Object {$_.DriveLetter} | "
        "Select-Object -ExpandProperty DriveLetter",
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        letters = []
        for line in result.stdout.splitlines():
            line = line.strip()
            if len(line) == 1 and line.isalpha():
                letters.append(line.upper())
        logger.debug("PowerShell USB drive letters: %s", letters)
        return letters
    except Exception as exc:
        logger.debug("PowerShell USB detection failed: %s", exc)
        return []


def get_removable_drives() -> List[DriveInfo]:
    """Return a list of currently connected removable / hot-plug drives."""
    drives: List[DriveInfo] = []

    if os.name != "nt":
        return _get_removable_drives_linux()

    # Pass 1: PowerShell Get-Disk (catches all USB drives including those
    # reported as DRIVE_FIXED by older ctypes path)
    ps_letters = _get_usb_drive_letters_powershell()
    seen_letters: set = set()

    def _drive_info_for(letter: str) -> "Optional[DriveInfo]":
        drive = f"{letter}:\\"
        label_buf = ctypes.create_unicode_buffer(261)
        try:
            ctypes.windll.kernel32.GetVolumeInformationW(
                drive, label_buf, ctypes.sizeof(label_buf),
                None, None, None, None, 0,
            )
            label = label_buf.value or ""
        except Exception:
            label = ""
        try:
            usage    = shutil.disk_usage(drive)
            free_gb  = usage.free  / (1024 ** 3)
            total_gb = usage.total / (1024 ** 3)
        except Exception:
            free_gb = total_gb = 0.0
        return DriveInfo(letter=drive, label=label, free_gb=free_gb, total_gb=total_gb)

    for letter in ps_letters:
        info = _drive_info_for(letter)
        if info:
            drives.append(info)
            seen_letters.add(letter)
            logger.debug("Detected USB drive via PowerShell: %s", info.display_name)

    # Pass 2: ctypes fallback — catches anything PowerShell missed (e.g. older
    # Windows, SD card readers, or PowerShell execution policy restrictions)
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

        if letter in seen_letters:
            continue

        drive = f"{letter}:\\"

        try:
            drive_type = ctypes.windll.kernel32.GetDriveType(drive)
        except Exception:
            continue

        if drive_type == DRIVE_REMOVABLE:
            is_removable = True
        elif drive_type == DRIVE_FIXED:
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
