"""
PhotoManager — discovers and parses photo files deposited by cameras via FTP.

File naming convention for Keyence cameras (configurable via regex in config.json):
  <CAMERA>_<YYYYMMDD>_<HHMMSS>_<PARTID>.<ext>
  e.g.  IV3_20240311_143022_PART_A001.jpg
        VS_20240311_143105_PART_A001.bmp

PhotoInfo is a dataclass carrying the parsed metadata plus the full file path.
"""

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from utils.logger import setup_logger

logger = setup_logger("hmi.ftp.photo_manager")

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".bmp", ".png", ".tif", ".tiff"}


@dataclass
class PhotoInfo:
    path: str
    filename: str
    camera: str = ""
    date: str = ""
    time: str = ""
    part: str = ""
    extra: Dict[str, str] = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        parts = [p for p in (self.camera, self.date, self.time, self.part) if p]
        return "  |  ".join(parts) if parts else self.filename

    @property
    def datetime_str(self) -> str:
        if self.date and self.time:
            d, t = self.date, self.time
            return f"{d[:4]}-{d[4:6]}-{d[6:]}  {t[:2]}:{t[2:4]}:{t[4:]}"
        return ""


class PhotoManager:
    def __init__(self, watch_directory: str, filename_pattern: str, max_photos: int = 200):
        self.watch_directory = watch_directory
        self.max_photos = max_photos
        self._pattern = re.compile(filename_pattern, re.IGNORECASE) if filename_pattern else None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def scan(self) -> List[PhotoInfo]:
        """Scan watch_directory recursively and return PhotoInfo list, newest first."""
        if not os.path.isdir(self.watch_directory):
            return []

        photos: List[PhotoInfo] = []
        for dirpath, _dirs, filenames in os.walk(self.watch_directory):
            for name in filenames:
                ext = os.path.splitext(name)[1].lower()
                if ext not in IMAGE_EXTENSIONS:
                    continue
                photos.append(self._parse(os.path.join(dirpath, name)))

        photos.sort(key=lambda p: os.path.getmtime(p.path), reverse=True)
        return photos[: self.max_photos]

    def latest_in(self, directory: str) -> Optional[PhotoInfo]:
        """Return the most recently modified image anywhere under *directory*, or None."""
        if not os.path.isdir(directory):
            return None

        best_path: Optional[str] = None
        best_mtime: float = -1.0

        for dirpath, _dirs, filenames in os.walk(directory):
            for name in filenames:
                ext = os.path.splitext(name)[1].lower()
                if ext not in IMAGE_EXTENSIONS:
                    continue
                path = os.path.join(dirpath, name)
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    continue
                if mtime > best_mtime:
                    best_mtime = mtime
                    best_path = path

        return self._parse(best_path) if best_path else None

    def parse_filename(self, path: str) -> PhotoInfo:
        """Public single-file parse (used by FTP on_file_received callback)."""
        return self._parse(path)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _parse(self, path: str) -> PhotoInfo:
        filename = os.path.basename(path)
        stem = os.path.splitext(filename)[0]

        info = PhotoInfo(path=path, filename=filename)

        if self._pattern is None:
            return info

        m = self._pattern.search(stem)
        if m is None:
            logger.debug("Filename '%s' did not match pattern", filename)
            return info

        groups = m.groupdict()
        info.camera = groups.pop("camera", "")
        info.date   = groups.pop("date",   "")
        info.time   = groups.pop("time",   "")
        info.part   = groups.pop("part",   "")
        info.extra  = {k: v for k, v in groups.items() if v is not None}
        return info
