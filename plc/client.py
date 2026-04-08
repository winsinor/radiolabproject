"""
PLCClient — thin wrapper around pylogix providing read/write with auto-reconnect.

Supported tag types: BOOL, DINT, STRING (pylogix handles type detection via CIP).
"""

import logging
from typing import Any, Dict, List, Optional

try:
    from pylogix import PLC
except ImportError:
    PLC = None  # allows import on dev machines without pylogix installed

logger = logging.getLogger("hmi.plc.client")


class PLCClient:
    def __init__(self, ip_address: str, slot: int = 0):
        self.ip_address = ip_address
        self.slot = slot
        self.connected = False
        self._plc: Optional[Any] = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _open(self) -> bool:
        """Prepare a pylogix PLC object. Does NOT set connected=True because
        pylogix opens the TCP socket lazily on the first Read/Write call, not here."""
        if PLC is None:
            logger.error("pylogix is not installed — PLC communication unavailable")
            return False
        try:
            plc = PLC()
            plc.IPAddress = self.ip_address
            plc.ProcessorSlot = self.slot
            self._plc = plc
            # connected stays False until a Read actually succeeds
            logger.info("PLC object prepared for %s slot %d", self.ip_address, self.slot)
            return True
        except Exception as exc:
            logger.error("Failed to prepare PLC object: %s", exc)
            self._plc = None
            return False

    def _close(self) -> None:
        if self._plc is not None:
            try:
                self._plc.Close()
            except Exception:
                pass
            self._plc = None
        self.connected = False

    def _ensure_connected(self) -> bool:
        if self._plc is None:
            return self._open()
        return True

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def read_tags(self, tag_names: List[str]) -> Dict[str, Any]:
        """
        Read a list of tag names. Returns {tag_name: value}.
        Values are None for tags that could not be read.
        Automatically reconnects if the connection was lost.
        """
        if not tag_names:
            return {}

        if not self._ensure_connected():
            return {t: None for t in tag_names}

        results: Dict[str, Any] = {}
        any_success = False
        try:
            if len(tag_names) == 1:
                ret = self._plc.Read(tag_names[0])
                if ret.Status == "Success":
                    results[tag_names[0]] = ret.Value
                    any_success = True
                else:
                    results[tag_names[0]] = None
                    logger.debug("Read %s: %s", tag_names[0], ret.Status)
            else:
                ret_list = self._plc.Read(tag_names)
                if not isinstance(ret_list, list):
                    ret_list = [ret_list]
                for tag, ret in zip(tag_names, ret_list):
                    if ret.Status == "Success":
                        results[tag] = ret.Value
                        any_success = True
                    else:
                        results[tag] = None
                        logger.debug("Read %s: %s", tag, ret.Status)
        except Exception as exc:
            logger.warning("Read failed, marking disconnected: %s", exc)
            self._close()
            return {t: None for t in tag_names}

        # Only mark connected if at least one tag actually came back successfully.
        # This prevents showing "Connected" when the socket opened but the PLC
        # rejected all reads (wrong IP, firewall, PLC not in Run mode, etc.).
        self.connected = any_success
        if not any_success:
            logger.debug("No tags read successfully — marking disconnected")

        return results

    def write_tag(self, tag_name: str, value: Any) -> bool:
        """
        Write a single tag. Returns True on success.
        pylogix infers the data type from the PLC controller.
        """
        if not self._ensure_connected():
            logger.error("Cannot write %s — not connected", tag_name)
            return False

        try:
            ret = self._plc.Write(tag_name, value)
            if ret.Status == "Success":
                logger.info("Wrote %s = %r", tag_name, value)
                return True
            else:
                logger.warning("Write %s failed: %s", tag_name, ret.Status)
                return False
        except Exception as exc:
            logger.warning("Write exception for %s: %s", tag_name, exc)
            self._close()
            return False

    def close(self) -> None:
        self._close()
        logger.info("PLC connection closed")
