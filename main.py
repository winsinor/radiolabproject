"""
main.py — entry point for the Machine HMI application.

Startup sequence:
  1. Load config.json
  2. Start the FTP server (daemon thread)
  3. Create the Qt application and MainWindow
  4. Start the PLCPoller (QThread) and connect its signals
  5. Enter the Qt event loop
  6. On exit: stop PLCPoller cleanly

Run:
  python main.py
"""

import json
import logging
import os
import sys
from typing import Any

from PyQt5.QtCore import pyqtSlot
from PyQt5.QtWidgets import QApplication, QMessageBox

from ftp.photo_manager import PhotoManager
from ftp.server import FTPServer
from hmi.main_window import MainWindow
from plc.client import PLCClient
from plc.poller import PLCPoller
from utils.logger import setup_logger

logger = setup_logger("hmi")

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")


def load_config() -> dict:
    if not os.path.isfile(CONFIG_PATH):
        logger.error("config.json not found at %s", CONFIG_PATH)
        sys.exit(1)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def main() -> None:
    logger.info("=== Machine HMI starting ===")

    cfg = load_config()
    plc_cfg    = cfg["plc"]
    ftp_cfg    = cfg["ftp"]
    hmi_cfg    = cfg["hmi"]
    photo_cfg  = cfg["photos"]

    # ------------------------------------------------------------------
    # 1. FTP server
    # ------------------------------------------------------------------
    photo_manager = PhotoManager(
        watch_directory=photo_cfg["watch_directory"],
        filename_pattern=photo_cfg.get("filename_pattern", ""),
        max_photos=photo_cfg.get("max_photos_displayed", 200),
    )

    ftp_server = FTPServer(
        root_directory=ftp_cfg["root_directory"],
        port=ftp_cfg.get("port", 21),
        passive_ports=tuple(ftp_cfg.get("passive_ports", [60000, 60100])),
        max_connections=ftp_cfg.get("max_connections", 10),
        on_file_received=None,  # wired after window exists
    )
    ftp_server.start()

    # ------------------------------------------------------------------
    # 2. Qt application + MainWindow
    # ------------------------------------------------------------------
    app = QApplication(sys.argv)
    app.setApplicationName(hmi_cfg.get("title", "Machine HMI"))

    plc_client = PLCClient(
        ip_address=plc_cfg["ip_address"],
        slot=plc_cfg.get("slot", 0),
    )

    def write_tag(tag: str, value: Any) -> None:
        """Called from the GUI thread when the user writes a tag."""
        ok = plc_client.write_tag(tag, value)
        if not ok:
            logger.warning("Write failed: %s = %r", tag, value)

    tags = plc_cfg.get("tags", {})
    bits    = tags.get("bits",    [])
    dints   = tags.get("dints",   [])
    strings = tags.get("strings", [])

    window = MainWindow(
        bits=bits,
        dints=dints,
        strings=strings,
        write_callback=write_tag,
        photo_manager=photo_manager,
        title=hmi_cfg.get("title", "Machine HMI"),
        fullscreen=hmi_cfg.get("fullscreen", True),
    )

    # Wire FTP on_file_received → window.notify_new_photo
    # (Re-assign server's callback now that the window exists)
    ftp_server.on_file_received = window.notify_new_photo

    # ------------------------------------------------------------------
    # 3. PLC poller
    # ------------------------------------------------------------------
    poller = PLCPoller(
        ip_address=plc_cfg["ip_address"],
        slot=plc_cfg.get("slot", 0),
        bits=bits,
        dints=dints,
        strings=strings,
        poll_interval_ms=plc_cfg.get("poll_interval_ms", 500),
    )

    poller.tags_updated.connect(window.on_tags_updated)
    poller.connection_status.connect(window.on_connection_status)
    poller.start()

    logger.info("HMI ready — PLC: %s  FTP port: %d", plc_cfg["ip_address"], ftp_cfg.get("port", 21))

    # ------------------------------------------------------------------
    # 4. Run event loop
    # ------------------------------------------------------------------
    exit_code = app.exec_()

    # ------------------------------------------------------------------
    # 5. Cleanup
    # ------------------------------------------------------------------
    logger.info("Shutting down…")
    poller.stop()
    poller.wait(3000)
    ftp_server.stop()
    plc_client.close()
    logger.info("=== Machine HMI stopped ===")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
