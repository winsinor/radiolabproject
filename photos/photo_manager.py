"""
PhotoManager — discovers and parses photo files deposited by cameras.

File naming convention for Keyence cameras (configurable via regex in config.json):
  <CAMERA>_<YYYYMMDD>_<HHMMSS>_<PARTID>.<ext>
  e.g.  IV3_20240311_143022_PART_A001.jpg
        VS_20240311_143105_PART_A001.bmp

PhotoInfo is a dataclass carrying the parsed metadata plus the full file path.
"""

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from utils.logger import setup_logger

logger = setup_logger("photos.photo_manager")

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".bmp", ".png", ".tif", ".tiff"}

# Month name lookup: index 1-12 → abbreviation
_MONTH_NAMES = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

# IV3 filename: ...RESULT_MonDDYYYY_HHMMSS...
# e.g. test_00264_001_NG_Apr142026_042752.jpeg
_IV3_PATTERN = re.compile(
    r'(?P<result>NG|OK)_'
    r'(?P<month>[A-Za-z]{3})(?P<day>\d{1,2})(?P<year>\d{4})_'
    r'(?P<time>\d{6})',
    re.IGNORECASE,
)
_MONTH_ABBR = {
    'jan': '01', 'feb': '02', 'mar': '03', 'apr': '04',
    'may': '05', 'jun': '06', 'jul': '07', 'aug': '08',
    'sep': '09', 'oct': '10', 'nov': '11', 'dec': '12',
}


@dataclass
class PhotoInfo:
    path: str
    filename: str
    camera: str = ""
    date: str = ""    # YYYYMMDD
    time: str = ""    # HHMMSS
    part: str = ""
    result: str = ""  # "NG", "OK", or "" (IV3 pass/fail)
    extra: Dict[str, str] = field(default_factory=dict)

    def fmt_date(self) -> str:
        """Format YYYYMMDD → 'Mon D YYYY' (e.g. 'Apr 14 2026')."""
        if len(self.date) == 8:
            try:
                return (f"{_MONTH_NAMES[int(self.date[4:6])]} "
                        f"{int(self.date[6:])} {self.date[:4]}")
            except (ValueError, IndexError):
                pass
        return self.date

    def fmt_time(self) -> str:
        """Format HHMMSS → 'HH:MM:SS'."""
        t = self.time
        return f"{t[:2]}:{t[2:4]}:{t[4:]}" if len(t) == 6 else t

    @property
    def display_name(self) -> str:
        if self.result:
            date_str = self.fmt_date()
            time_str = self.fmt_time()
            line2 = "  ".join(p for p in (date_str, time_str) if p)
            return f"{self.result}\n{line2}" if line2 else self.result
        parts = [p for p in (self.camera, self.date, self.time, self.part) if p]
        return "  |  ".join(parts) if parts else self.filename

    @property
    def datetime_str(self) -> str:
        date_str = self.fmt_date()
        time_str = self.fmt_time()
        if date_str and time_str:
            return f"{date_str}  {time_str}"
        return date_str or time_str or ""


class PhotoManager:
    def __init__(self, watch_directory: str, filename_pattern: str, max_photos: int = 200):
        self.watch_directory = watch_directory
        self.max_photos = max_photos
        self._pattern = re.compile(filename_pattern, re.IGNORECASE) if filename_pattern else None
        # Cache: folder path → (folder_mtime, PhotoInfo or None)
        self._latest_cache: Dict[str, Tuple[float, Optional["PhotoInfo"]]] = {}
        if not os.path.isdir(watch_directory):
            logger.warning("Watch directory not found at startup: %s", watch_directory)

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
        """Return the most recently modified image anywhere under *directory*, or None.

        Results are cached by the directory's own mtime so repeated calls on an
        unchanged folder return immediately (O(1)) instead of re-walking the tree.
        """
        if not os.path.isdir(directory):
            return None

        try:
            dir_mtime = os.path.getmtime(directory)
        except OSError:
            dir_mtime = -1.0

        cached = self._latest_cache.get(directory)
        if cached is not None and cached[0] == dir_mtime:
            return cached[1]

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

        result = self._parse(best_path) if best_path else None
        self._latest_cache[directory] = (dir_mtime, result)
        return result

    def parse_filename(self, path: str) -> PhotoInfo:
        """Parse a single file path into a PhotoInfo."""
        return self._parse(path)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _parse(self, path: str) -> PhotoInfo:
        filename = os.path.basename(path)
        stem = os.path.splitext(filename)[0]

        info = PhotoInfo(path=path, filename=filename)

        # Try IV3 pattern first: ...RESULT_MonDDYYYY_HHMMSS...
        m = _IV3_PATTERN.search(stem)
        if m:
            month_num = _MONTH_ABBR.get(m.group('month').lower(), '00')
            info.date   = f"{m.group('year')}{month_num}{m.group('day').zfill(2)}"
            info.time   = m.group('time')
            info.result = m.group('result').upper()
            return info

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
