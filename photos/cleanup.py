"""
photos/cleanup.py — Dual-retention cleanup for high-frequency FTP camera folders.

Each cleanup cycle per folder:
  Pass 1 (age)   — delete any file older than max_age_hours, regardless of count.
  Pass 2 (count) — if file count still exceeds upper_limit, sort oldest-first and
                   delete until count reaches lower_limit.

FTP-write safety: files modified within min_age_seconds are never touched.
"""

import os
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from PyQt5.QtCore import QThread

from utils.logger import setup_logger

logger = setup_logger("photos.cleanup")

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".bmp", ".png", ".tif", ".tiff"}
_DEFAULT_MIN_AGE_SECONDS = 4
_DEFAULT_MAX_DELETE_PER_CYCLE = 200


@dataclass
class FolderCleanupConfig:
    target: int = 500
    upper: int = 550
    lower: int = 450
    max_age_hours: float = 24.0   # 0 disables age-based cleanup
    max_delete_per_cycle: int = _DEFAULT_MAX_DELETE_PER_CYCLE
    enabled: bool = True

    @classmethod
    def from_dict(cls, d: dict) -> "FolderCleanupConfig":
        return cls(
            target=int(d.get("target", 500)),
            upper=int(d.get("upper", 550)),
            lower=int(d.get("lower", 450)),
            max_age_hours=float(d.get("max_age_hours", 24.0)),
            max_delete_per_cycle=int(d.get("max_delete_per_cycle", _DEFAULT_MAX_DELETE_PER_CYCLE)),
            enabled=bool(d.get("enabled", True)),
        )


def clean_folder(
    folder_path: str,
    cfg: FolderCleanupConfig,
    min_age_seconds: float = _DEFAULT_MIN_AGE_SECONDS,
) -> None:
    """Run one cleanup cycle on folder_path. No-op if folder is absent or disabled."""
    if not cfg.enabled or not os.path.isdir(folder_path):
        return

    now = time.time()
    safe_cutoff = now - min_age_seconds

    # Collect all image files, skipping anything too new to be safe
    entries: List[Tuple[float, str]] = []
    try:
        for dirpath, _dirs, filenames in os.walk(folder_path):
            for name in filenames:
                if os.path.splitext(name)[1].lower() not in _IMAGE_EXTENSIONS:
                    continue
                full_path = os.path.join(dirpath, name)
                try:
                    mtime = os.path.getmtime(full_path)
                except OSError:
                    continue
                if mtime > safe_cutoff:
                    continue  # FTP write may still be in progress
                entries.append((mtime, full_path))
    except OSError as exc:
        logger.error("Cannot scan %s: %s", folder_path, exc)
        return

    folder_name = os.path.basename(folder_path)
    deleted = 0
    budget = cfg.max_delete_per_cycle

    # ------------------------------------------------------------------
    # Pass 1: Age-based deletion
    # ------------------------------------------------------------------
    if cfg.max_age_hours > 0:
        age_cutoff = now - cfg.max_age_hours * 3600.0
        age_targets = [path for mtime, path in entries if mtime < age_cutoff]
        if age_targets:
            logger.info(
                "[%s] Age cleanup: %d file(s) exceed %.1fh — deleting",
                folder_name, len(age_targets), cfg.max_age_hours,
            )
        age_deleted_paths: set = set()
        for path in age_targets:
            if deleted >= budget:
                break
            try:
                os.remove(path)
                age_deleted_paths.add(path)
                deleted += 1
            except OSError as exc:
                logger.warning("[%s] Delete failed: %s — %s", folder_name, path, exc)
        if age_deleted_paths:
            entries = [(m, p) for m, p in entries if p not in age_deleted_paths]

    # ------------------------------------------------------------------
    # Pass 2: Count-based deletion
    # ------------------------------------------------------------------
    count_before = len(entries)
    if count_before > cfg.upper:
        to_delete = min(count_before - cfg.lower, budget - deleted)
        if to_delete > 0:
            entries.sort()  # ascending mtime → oldest first (only sort when needed)
            oldest = entries[:to_delete]
            logger.info(
                "[%s] Count cleanup: %d files → deleting %d oldest → target %d",
                folder_name, count_before, to_delete, cfg.lower,
            )
            count_deleted = 0
            for _mtime, path in oldest:
                try:
                    os.remove(path)
                    count_deleted += 1
                    deleted += 1
                except OSError as exc:
                    logger.warning("[%s] Delete failed: %s — %s", folder_name, path, exc)
            logger.info(
                "[%s] Count after cleanup: %d",
                folder_name, count_before - count_deleted,
            )


class CleanupWorker(QThread):
    """Background thread that periodically cleans camera photo folders."""

    def __init__(
        self,
        base_directory: str,
        folder_configs: Dict[str, FolderCleanupConfig],
        interval_seconds: float = 15.0,
        min_age_seconds: float = _DEFAULT_MIN_AGE_SECONDS,
        parent=None,
    ):
        super().__init__(parent)
        self._base_dir = base_directory
        self._folder_configs = folder_configs
        self._interval = interval_seconds
        self._min_age = min_age_seconds
        self._stop_flag = False

    def run(self) -> None:
        logger.info(
            "CleanupWorker started — %d folder(s), interval %.0fs",
            len(self._folder_configs), self._interval,
        )
        while not self._stop_flag:
            for folder_name, cfg in self._folder_configs.items():
                if self._stop_flag:
                    break
                folder_path = os.path.join(self._base_dir, folder_name)
                try:
                    clean_folder(folder_path, cfg, self._min_age)
                except Exception as exc:  # noqa: BLE001
                    logger.error("Unhandled error cleaning %s: %s", folder_name, exc)

            elapsed = 0.0
            while elapsed < self._interval and not self._stop_flag:
                self.msleep(500)
                elapsed += 0.5

        logger.info("CleanupWorker stopped")

    def stop(self) -> None:
        self._stop_flag = True
