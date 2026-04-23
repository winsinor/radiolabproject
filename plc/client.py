"""
PLCClient — thin wrapper around pylogix providing read/write with auto-reconnect.

Supported tag types: BOOL, DINT, STRING (pylogix handles type detection via CIP).

Tag routing in read_tags:
  base[n]           (2+ indices, same base) → single array read with count
  base[n].member    (UDT array member)      → dedicated UDT batch
  everything else   (simple scalars)        → scalar batch
"""

import logging
import re
from typing import Any, Dict, List, Optional

try:
    from pylogix import PLC
except ImportError:
    PLC = None  # allows import on dev machines without pylogix installed

logger = logging.getLogger("hmi.plc.client")

# "Program:MainProgram.Alarm[0]"       → base="Program:MainProgram.Alarm", idx=0
_INDEXED_TAG_RE = re.compile(r'^(.+)\[(\d+)\]$')

# "Program:MainProgram.Recipes[0].Name" (array element + struct member)
_UDT_MEMBER_RE = re.compile(r'^.+\[\d+\]\..+')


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

    def _do_batch_read(self, tags: List[str], fallback_individual: bool = False) -> Dict[str, Any]:
        """Issue a single pylogix Read() call for a list of tags.

        Returns {tag: value_or_None}.  Raises on network/socket errors so the
        caller can decide whether to close.  Swallows AttributeError (pylogix
        internal regex failure on unusual tag paths) without raising so it does
        NOT trigger a disconnect.

        When fallback_individual=True and the batch raises AttributeError, each
        tag is retried individually so one bad path doesn't poison the rest.
        """
        results: Dict[str, Any] = {t: None for t in tags}
        if not tags or self._plc is None:
            return results
        try:
            if len(tags) == 1:
                ret = self._plc.Read(tags[0])
                if ret.Status == "Success":
                    results[tags[0]] = ret.Value
                else:
                    logger.debug("Read %s: %s", tags[0], ret.Status)
            else:
                ret_list = self._plc.Read(tags)
                if not isinstance(ret_list, list):
                    ret_list = [ret_list]
                for tag, ret in zip(tags, ret_list):
                    if ret.Status == "Success":
                        results[tag] = ret.Value
                    else:
                        logger.debug("Read %s: %s", tag, ret.Status)
        except AttributeError:
            # pylogix tag-path regex returned None → parse error, NOT a network fault.
            # The TCP connection is still alive; don't close it.
            if fallback_individual and self._plc is not None:
                logger.debug(
                    "Batch read failed (pylogix parse error), retrying %d tag(s) individually",
                    len(tags),
                )
                for tag in tags:
                    if self._plc is None:
                        break
                    try:
                        ret = self._plc.Read(tag)
                        if ret.Status == "Success":
                            results[tag] = ret.Value
                        else:
                            logger.debug("Read %s: %s", tag, ret.Status)
                    except AttributeError:
                        logger.debug("Individual read also failed for %s (unsupported path)", tag)
                    except Exception:
                        raise  # re-raise network errors
            else:
                logger.warning(
                    "pylogix failed to parse %d tag(s) in batch — tag path format may be "
                    "unsupported (e.g. UDT array members).  Values will be None.",
                    len(tags),
                )
        # Let other exceptions (OSError, TimeoutError, …) propagate so the caller
        # can call _close() and mark the PLC as disconnected.
        return results

    def _read_scalar_batch(self, tags: List[str]) -> Dict[str, Any]:
        """Read plain (non-indexed) scalar tags as one batch.

        Falls back to per-tag reads on AttributeError so one problematic tag
        path doesn't silently zero out all display values.
        """
        if not tags:
            return {}
        try:
            return self._do_batch_read(tags, fallback_individual=True)
        except Exception as exc:
            logger.warning("Read failed, marking disconnected: %s", exc)
            self._close()
            return {t: None for t in tags}

    def _read_udt_batch(self, tags: List[str]) -> Dict[str, Any]:
        """Read UDT array-member tags (base[n].member) in their own batch.

        Kept separate from the scalar batch so a parse failure here does not
        prevent simple scalars from being read.
        """
        if not tags or self._plc is None:
            return {t: None for t in tags}
        try:
            return self._do_batch_read(tags)
        except Exception as exc:
            logger.warning("UDT batch read failed: %s", exc)
            return {t: None for t in tags}

    def _read_indexed_group(self, base: str, idx_map: Dict[int, str]) -> Dict[str, Any]:
        """Read base[0]..base[max] as a single array call and distribute results.

        Uses plc.Read(base, count) which avoids pylogix regex failures that occur
        when program-scoped indexed tags (Program:X.Tag[n]) are read individually
        inside a mixed-tag batch.
        """
        results: Dict[str, Any] = {tag: None for tag in idx_map.values()}
        if self._plc is None:
            return results
        max_idx = max(idx_map.keys())
        count = max_idx + 1
        try:
            ret = self._plc.Read(base, count)
            if ret.Status == "Success":
                arr = ret.Value if isinstance(ret.Value, list) else [ret.Value]
                for idx, tag in idx_map.items():
                    results[tag] = arr[idx] if idx < len(arr) else None
            else:
                logger.debug("Array read %s[0:%d]: %s", base, count, ret.Status)
        except Exception as exc:
            logger.warning("Array read failed for %s[0:%d]: %s", base, count, exc)
        return results

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def read_tags(self, tag_names: List[str]) -> Dict[str, Any]:
        """
        Read a list of tag names. Returns {tag_name: value}.
        Values are None for tags that could not be read.

        Tags are routed to three read strategies:
          - Simple scalars       → one batch read
          - UDT array members    → separate batch (parse errors isolated)
          - Indexed groups (n≥2) → single plc.Read(base, count) array call
        """
        if not tag_names:
            return {}

        if not self._ensure_connected():
            return {t: None for t in tag_names}

        scalar_tags: List[str] = []
        udt_tags: List[str] = []
        indexed_groups: Dict[str, Dict[int, str]] = {}

        for tag in tag_names:
            if _UDT_MEMBER_RE.match(tag):
                udt_tags.append(tag)
            else:
                m = _INDEXED_TAG_RE.match(tag)
                if m:
                    base, idx = m.group(1), int(m.group(2))
                    indexed_groups.setdefault(base, {})[idx] = tag
                else:
                    scalar_tags.append(tag)

        # Single-element indexed groups: no array-read benefit, treat as scalars
        for base in list(indexed_groups.keys()):
            if len(indexed_groups[base]) == 1:
                scalar_tags.extend(indexed_groups.pop(base).values())

        results: Dict[str, Any] = {}
        any_success = False

        scalar_results = self._read_scalar_batch(scalar_tags)
        results.update(scalar_results)
        if any(v is not None for v in scalar_results.values()):
            any_success = True

        udt_results = self._read_udt_batch(udt_tags)
        results.update(udt_results)
        if any(v is not None for v in udt_results.values()):
            any_success = True

        for base, idx_map in indexed_groups.items():
            group_results = self._read_indexed_group(base, idx_map)
            results.update(group_results)
            if any(v is not None for v in group_results.values()):
                any_success = True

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
