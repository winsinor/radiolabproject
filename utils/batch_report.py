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
"""

import csv
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Tuple

logger = logging.getLogger("hmi.batch_report")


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

    def write(self, tag_values: Dict[str, Any]) -> str:
        """Write a CSV batch report and return the file path."""
        os.makedirs(self._output_dir, exist_ok=True)
        ts = datetime.now()
        filename = f"batch_report_{ts.strftime('%Y-%m-%d_%H-%M-%S')}.csv"
        path = os.path.join(self._output_dir, filename)

        rows = self.generate_rows(tag_values)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Batch Report"])
            w.writerow(["Generated", ts.strftime("%Y-%m-%d %H:%M:%S")])
            w.writerow([])
            w.writerow(["Field", "Value"])
            w.writerows(rows)

        os.chmod(path, 0o444)
        logger.info("Batch report written (read-only): %s", path)
        return path
