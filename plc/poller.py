"""
PLCPoller — QThread that continuously polls the PLC and emits Qt signals.

Signals:
  tags_updated(dict)      — fired each poll cycle with {tag_name: value}
  connection_status(bool) — fired when connected/disconnected state changes
"""

import time
from typing import Any, Dict, List

from PyQt5.QtCore import QThread, pyqtSignal

from plc.client import PLCClient
from utils.logger import setup_logger

logger = setup_logger("hmi.plc.poller")


class PLCPoller(QThread):
    tags_updated = pyqtSignal(dict)
    connection_status = pyqtSignal(bool)

    def __init__(
        self,
        ip_address: str,
        slot: int,
        bits: List[str],
        dints: List[str],
        strings: List[str],
        poll_interval_ms: int = 500,
    ):
        super().__init__()
        self.client = PLCClient(ip_address, slot)
        self.all_tags = bits + dints + strings
        self.poll_interval_s = poll_interval_ms / 1000.0
        self._running = False
        self._last_connected: bool = False

    def run(self) -> None:
        self._running = True
        logger.info(
            "PLCPoller started — %d tags, interval %.1fs",
            len(self.all_tags),
            self.poll_interval_s,
        )
        try:
            while self._running:
                start = time.monotonic()

                tag_values: Dict[str, Any] = self.client.read_tags(self.all_tags)

                # Detect connection state change
                now_connected = self.client.connected
                if now_connected != self._last_connected:
                    self.connection_status.emit(now_connected)
                    self._last_connected = now_connected
                    if now_connected:
                        logger.info("PLC connected")
                    else:
                        logger.warning("PLC disconnected")

                self.tags_updated.emit(tag_values)

                elapsed = time.monotonic() - start
                if elapsed > self.poll_interval_s * 1.5:
                    logger.debug(
                        "Poll overrun: %.2f s elapsed (interval %.2f s)",
                        elapsed, self.poll_interval_s,
                    )
                sleep_time = max(0.0, self.poll_interval_s - elapsed)
                # Sleep in small increments so stop() is responsive
                slept = 0.0
                while self._running and slept < sleep_time:
                    time.sleep(0.05)
                    slept += 0.05
        except Exception:
            logger.exception("PLCPoller thread crashed — polling stopped")
        finally:
            self.client.close()
            logger.info("PLCPoller stopped")

    def stop(self) -> None:
        self._running = False
