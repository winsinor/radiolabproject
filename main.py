"""
main.py — entry point for the Machine HMI application.

Startup sequence:
  1. Load config.json
  2. Normalise tag entries (plain strings → dicts with label)
  3. Build and apply themed stylesheet from style_template.qss
  4. Start the FTP server (daemon thread)
  5. Create the Qt application and MainWindow
  6. Start the PLCPoller (QThread) and connect its signals
  7. Enter the Qt event loop
  8. On exit: stop PLCPoller cleanly

Run:
  python main.py
"""

import json
import logging
import os
import sys
from typing import Any, List

# Force Qt to use software OpenGL BEFORE QApplication is created.
# Without this, Qt uses hardware-accelerated ANGLE/Direct3D presentation on
# Windows, which creates a GPU exclusive rendering context for the main window.
# When any other window (photo popup, export dialog) receives mouse focus,
# Windows resets that GPU context — visible as a "monitor disconnected" flash.
# Software rendering has no perceptible speed impact for a 2D industrial HMI.
os.environ.setdefault("QT_OPENGL", "software")

from PyQt5.QtWidgets import QApplication

from ftp.photo_manager import PhotoManager
from ftp.server import FTPServer
from hmi.main_window import MainWindow
from plc.client import PLCClient
from plc.poller import PLCPoller
from utils.logger import setup_logger

logger = setup_logger("hmi")

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
STYLE_TEMPLATE_PATH = os.path.join(
    os.path.dirname(__file__), "hmi", "resources", "style_template.qss"
)
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))


def load_config() -> dict:
    if not os.path.isfile(CONFIG_PATH):
        logger.error("config.json not found at %s", CONFIG_PATH)
        sys.exit(1)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def normalise_tag_entry(entry) -> dict:
    """Convert plain string or dict tag entry to canonical dict form.

    Plain string  → {"tag": entry, "label": <last segment>}
    Dict          → same dict, with "label" defaulting to last tag segment
    """
    if isinstance(entry, str):
        return {"tag": entry, "label": entry.split(".")[-1]}
    if isinstance(entry, dict):
        entry.setdefault("label", entry.get("tag", "").split(".")[-1])
        return entry
    logger.warning("Unexpected tag entry type %s: %r", type(entry), entry)
    return {"tag": str(entry), "label": str(entry)}


def normalise_tags(tags_cfg: dict) -> dict:
    """Return a copy of the tags dict with all entries normalised to dicts."""
    return {
        "bits":    [normalise_tag_entry(e) for e in tags_cfg.get("bits",    [])],
        "dints":   [normalise_tag_entry(e) for e in tags_cfg.get("dints",   [])],
        "strings": [normalise_tag_entry(e) for e in tags_cfg.get("strings", [])],
    }


def build_stylesheet(theme: dict) -> str:
    """Load style_template.qss and substitute {token} placeholders from theme."""
    if not os.path.isfile(STYLE_TEMPLATE_PATH):
        logger.warning("Style template not found: %s", STYLE_TEMPLATE_PATH)
        return ""
    with open(STYLE_TEMPLATE_PATH, "r", encoding="utf-8") as f:
        qss = f.read()
    for key, value in theme.items():
        qss = qss.replace("{" + key + "}", value)
    return qss


def main() -> None:
    logger.info("=== Machine HMI starting ===")

    cfg = load_config()
    plc_cfg   = cfg["plc"]
    ftp_cfg   = cfg["ftp"]
    hmi_cfg   = cfg["hmi"]
    photo_cfg = cfg["photos"]

    # ------------------------------------------------------------------
    # Normalise tag entries
    # ------------------------------------------------------------------
    tag_dicts = normalise_tags(plc_cfg.get("tags", {}))
    bit_dicts    = tag_dicts["bits"]
    dint_dicts   = tag_dicts["dints"]
    string_dicts = tag_dicts["strings"]

    # Flat tag name lists used by the poller
    bit_names    = [d["tag"] for d in bit_dicts]
    dint_names   = [d["tag"] for d in dint_dicts]
    string_names = [d["tag"] for d in string_dicts]

    # Collect all diagram state/write tags so the poller reads them too
    diagram_cfg = hmi_cfg.get("diagram", {})
    if diagram_cfg.get("enabled", False):
        extra_bits = set()
        for ind in diagram_cfg.get("indicators", []):
            extra_bits.add(ind.get("tag", ""))
        for btn in diagram_cfg.get("buttons", []):
            extra_bits.add(btn.get("write_tag", ""))
            extra_bits.add(btn.get("state_tag", ""))
        extra_bits.discard("")
        for t in extra_bits:
            if t not in bit_names:
                bit_names.append(t)

        # Numeric display tags are integer reads
        for nd in diagram_cfg.get("numeric_displays", []):
            t = nd.get("tag", "")
            if t and t not in dint_names:
                dint_names.append(t)

        # Multistate indicator tags are DINT reads
        for ms in diagram_cfg.get("multistate_indicators", []):
            t = ms.get("tag", "")
            if t and t not in dint_names:
                dint_names.append(t)

        # Numeric input display tags (DINT reads)
        for ni in diagram_cfg.get("numeric_inputs", []):
            t = ni.get("display_tag", "")
            if t and t not in dint_names:
                dint_names.append(t)

        # String displays (STRING reads)
        for sd in diagram_cfg.get("string_displays", []):
            t = sd.get("tag", "")
            if t and t not in string_names:
                string_names.append(t)

        # String input display tags (STRING reads)
        for si in diagram_cfg.get("string_inputs", []):
            t = si.get("display_tag", "")
            if t and t not in string_names:
                string_names.append(t)

    # Camera-strip refresh trigger tag (BOOL read, oneshot from PLC)
    camera_trigger_tag = hmi_cfg.get("camera_strip_trigger_tag", "")
    if camera_trigger_tag and camera_trigger_tag not in bit_names:
        bit_names.append(camera_trigger_tag)

    # ------------------------------------------------------------------
    # 1. FTP server
    # ------------------------------------------------------------------
    photo_manager = PhotoManager(
        watch_directory=photo_cfg["watch_directory"],
        filename_pattern=photo_cfg.get("filename_pattern", ""),
        max_photos=photo_cfg.get("max_photos_displayed", 200),
    )

    ftp_server = None
    if ftp_cfg.get("enabled", True):
        ftp_server = FTPServer(
            root_directory=ftp_cfg["root_directory"],
            port=ftp_cfg.get("port", 21),
            passive_ports=tuple(ftp_cfg.get("passive_ports", [60000, 60100])),
            max_connections=ftp_cfg.get("max_connections", 10),
            on_file_received=None,  # wired after window exists
        )
        try:
            ftp_server.start()
        except OSError:
            # Port already in use — logged in detail by FTPServer.start().
            # The HMI can still run for PLC monitoring; cameras just won't upload
            # until the port conflict is resolved and the HMI is restarted.
            logger.warning("FTP server could not start — HMI continuing without FTP.")
            ftp_server = None

    # ------------------------------------------------------------------
    # 2. Qt application
    # ------------------------------------------------------------------
    app = QApplication(sys.argv)
    app.setApplicationName(hmi_cfg.get("title", "Machine HMI"))

    theme = hmi_cfg.get("theme", {})
    stylesheet = build_stylesheet(theme)
    if stylesheet:
        app.setStyleSheet(stylesheet)

    # ------------------------------------------------------------------
    # 3. PLC write callback
    # ------------------------------------------------------------------
    plc_client = PLCClient(
        ip_address=plc_cfg["ip_address"],
        slot=plc_cfg.get("slot", 0),
    )

    def write_tag(tag: str, value: Any) -> None:
        """Called from the GUI thread when the user writes a tag."""
        ok = plc_client.write_tag(tag, value)
        if not ok:
            logger.warning("Write failed: %s = %r", tag, value)

    # ------------------------------------------------------------------
    # 4. MainWindow
    # ------------------------------------------------------------------
    window = MainWindow(
        bit_dicts=bit_dicts,
        dint_dicts=dint_dicts,
        string_dicts=string_dicts,
        write_callback=write_tag,
        photo_manager=photo_manager,
        title=hmi_cfg.get("title", "Machine HMI"),
        fullscreen=hmi_cfg.get("fullscreen", True),
        diagram_cfg=diagram_cfg,
        theme=theme,
        project_root=PROJECT_ROOT,
        camera_strip_trigger_tag=camera_trigger_tag,
    )

    # Wire FTP callback now that the window exists (avoids race condition)
    if ftp_server is not None:
        ftp_server.on_file_received = window.notify_new_photo

    # ------------------------------------------------------------------
    # 5. PLC poller
    # ------------------------------------------------------------------
    poller = PLCPoller(
        ip_address=plc_cfg["ip_address"],
        slot=plc_cfg.get("slot", 0),
        bits=bit_names,
        dints=dint_names,
        strings=string_names,
        poll_interval_ms=plc_cfg.get("poll_interval_ms", 500),
    )

    poller.tags_updated.connect(window.on_tags_updated)
    poller.connection_status.connect(window.on_connection_status)
    poller.start()

    logger.info(
        "HMI ready — PLC: %s  FTP port: %d",
        plc_cfg["ip_address"],
        ftp_cfg.get("port", 21),
    )

    # ------------------------------------------------------------------
    # 6. Run event loop
    # ------------------------------------------------------------------
    exit_code = app.exec_()

    # ------------------------------------------------------------------
    # 7. Cleanup
    # ------------------------------------------------------------------
    logger.info("Shutting down…")
    poller.stop()
    poller.wait(3000)
    if ftp_server is not None:
        ftp_server.stop()
    plc_client.close()
    logger.info("=== Machine HMI stopped ===")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
