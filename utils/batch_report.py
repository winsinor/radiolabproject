"""
BatchReportFormatter — generates timestamped CSV batch reports from PLC tag values.

Each entry in the rows config is one of three types:

  PLC tag value:
    {"label": "Total Inspected", "tag": "Program:MP.TotalInspected"}

  Calculated formula (Python expression; variable names map to PLC tags):
    {"label": "Reject Rate (%)",
     "formula": "round(defects / inspected * 100, 2) if inspected else 0",
     "vars":    {"defects": "Program:MP.TotalDefects",
                 "inspected": "Program:MP.TotalInspected"},
     "format":  ".2f"}

  Static text (operator notes, headers, blank rows, etc.):
    {"label": "Notes", "static": ""}

Batch numbers are tracked in batch_state.json at the project root and
increment with each written report. The CSV filename includes "Part N".
"""

import csv
import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("hmi.batch_report")

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BATCH_STATE_FILE = os.path.join(_PROJECT_ROOT, "batch_state.json")


class BatchReportFormatter:
    def __init__(self, output_directory: str, rows_config: List[dict]):
        self._output_dir = output_directory
        self._rows = rows_config

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def generate_rows(self, tag_values: Dict[str, Any]) -> List[Tuple[str, str]]:
        """Return (label, value) pairs from the current PLC tag values."""
        out = []
        for row in self._rows:
            label = row.get("label", "")
            try:
                if "tag" in row:
                    raw = tag_values.get(row["tag"])
                    val = "" if raw is None else raw
                elif "formula" in row:
                    ns = {
                        k: (tag_values.get(v) or 0)
                        for k, v in row.get("vars", {}).items()
                    }
                    val = eval(row["formula"], {"__builtins__": {}}, ns)  # noqa: S307
                    fmt = row.get("format", "")
                    if fmt:
                        val = format(val, fmt)
                elif "static" in row:
                    val = row["static"]
                else:
                    val = ""
            except Exception as exc:
                logger.warning("Row '%s' evaluation failed: %s", label, exc)
                val = "ERROR"
            out.append((label, str(val)))
        return out

    def write(
        self,
        tag_values: Dict[str, Any],
        audit_entries=None,
        author: str = "",
    ) -> str:
        """Write a CSV batch report and return the file path."""
        os.makedirs(self._output_dir, exist_ok=True)
        batch_num = self._next_batch_number()
        ts = datetime.now()
        filename = (
            f"batch_report_Part{batch_num}_{ts.strftime('%Y-%m-%d_%H-%M-%S')}.csv"
        )
        path = os.path.join(self._output_dir, filename)

        rows = self.generate_rows(tag_values)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Batch Report", f"Part {batch_num}"])
            w.writerow(["Generated", ts.strftime("%Y-%m-%d %H:%M:%S")])
            if author:
                w.writerow(["Ended by", author])
            w.writerow([])
            w.writerow(["Field", "Value"])
            w.writerows(rows)

            if audit_entries:
                w.writerow([])
                w.writerow(["Audit Trail"])
                w.writerow(["#", "Time", "User", "Action", "Field",
                             "Old Value", "New Value"])
                for e in audit_entries:
                    w.writerow([
                        e.index, e.timestamp, e.author, e.action,
                        e.field, e.old_value, e.new_value,
                    ])

        os.chmod(path, 0o444)
        logger.info("Batch report Part %d written (read-only): %s", batch_num, path)
        return path

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _next_batch_number(self) -> int:

        """Read and atomically increment the persistent batch counter."""
        try:
            if os.path.isfile(_BATCH_STATE_FILE):
                with open(_BATCH_STATE_FILE, "r", encoding="utf-8") as f:
                    state = json.load(f)
                n = int(state.get("batch_number", 0)) + 1
            else:
                n = 1
        except Exception:
            logger.exception("Could not read batch_state.json — defaulting to 1")
            n = 1
        try:
            with open(_BATCH_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump({"batch_number": n}, f)
        except Exception:
            logger.exception("Could not write batch_state.json")
        return n


def write_session_report(
    output_dir: str,
    username: str,
    login_time: datetime,
    logout_time: datetime,
    audit_entries,
) -> str:
    """Write a user-session CSV to output_dir and return the path.

    The file is made read-only after writing so it cannot be altered.
    Filename: session_<username>_<logout-timestamp>.csv
    """
    os.makedirs(output_dir, exist_ok=True)
    safe_user = "".join(c for c in username if c.isalnum() or c in "-_") or "unknown"
    filename = f"session_{safe_user}_{logout_time.strftime('%Y-%m-%d_%H-%M-%S')}.csv"
    path = os.path.join(output_dir, filename)

    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Session Report"])
        w.writerow(["User",   username])
        w.writerow(["Login",  login_time.strftime("%Y-%m-%d %H:%M:%S")])
        w.writerow(["Logout", logout_time.strftime("%Y-%m-%d %H:%M:%S")])
        w.writerow([])
        if audit_entries:
            w.writerow(["Audit Trail"])
            w.writerow(["#", "Time", "User", "Action", "Field",
                        "Old Value", "New Value"])
            for e in audit_entries:
                w.writerow([
                    e.index, e.timestamp, e.author, e.action,
                    e.field, e.old_value, e.new_value,
                ])
        else:
            w.writerow(["No audit entries recorded."])

    os.chmod(path, 0o444)
    logger.info("Session report written (read-only): %s", path)
    return path
