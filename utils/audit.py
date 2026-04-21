"""
AuditLogger — in-memory audit trail for user actions.

Entries accumulate during a batch/session and are flushed to CSV via
get_entries(). Call clear() after writing the batch report.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import List


@dataclass
class AuditEntry:
    index: int
    timestamp: str
    author: str
    action: str
    field: str = ""
    old_value: str = ""
    new_value: str = ""


class AuditLogger:
    def __init__(self):
        self._entries: List[AuditEntry] = []
        self._next_index: int = 1

    def log(
        self,
        author: str,
        action: str,
        field: str = "",
        old_value: str = "",
        new_value: str = "",
    ) -> None:
        self._entries.append(
            AuditEntry(
                index=self._next_index,
                timestamp=datetime.now().isoformat(sep=" ", timespec="seconds"),
                author=author,
                action=action,
                field=field,
                old_value=str(old_value),
                new_value=str(new_value),
            )
        )
        self._next_index += 1

    def get_entries(self) -> List[AuditEntry]:
        return list(self._entries)

    def clear(self) -> None:
        self._entries.clear()
        self._next_index = 1
