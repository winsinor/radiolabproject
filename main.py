"""
main.py — entry point for the Machine HMI application.

Startup sequence:
  1. Load config.json
  2. Normalise tag entries (plain strings → dicts with label)
  3. Build and apply themed stylesheet from style_template.qss
  4. Create the Qt application and MainWindow
  5. Start the PLCPoller (QThread) and connect its signals
  6. Enter the Qt event loop
  7. On exit: stop PLCPoller cleanly

Run:
  python main.py
"""

import json
import logging
import os
import sys
from typing import Any, List, Optional

# Force Qt to use software OpenGL BEFORE QApplication is created.
# Without this, Qt uses hardware-accelerated ANGLE/Direct3D presentation on
# Windows, which creates a GPU exclusive rendering context for the main window.
# When any other window (photo popup, export dialog) receives mouse focus,
# Windows resets that GPU context — visible as a "monitor disconnected" flash.
# Software rendering has no perceptible speed impact for a 2D industrial HMI.
os.environ.setdefault("QT_OPENGL", "software")

from PyQt5.QtWidgets import QApplication

from photos.cleanup import CleanupWorker, FolderCleanupConfig
from photos.photo_manager import PhotoManager
from hmi.main_window import MainWindow
from plc.client import PLCClient
from plc.poller import PLCPoller
from utils.audit import AuditLogger
from utils.logger import setup_logger
from utils.user_manager import UserManager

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
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except json.JSONDecodeError as exc:
        logger.error("config.json is malformed: %s", exc)
        sys.exit(1)
    # Validate required keys so later code gets a clear error instead of KeyError
    missing = []
    for section, keys in (("plc", ["ip_address"]), ("hmi", []), ("photos", ["watch_directory"])):
        if section not in cfg:
            missing.append(section)
            continue
        for key in keys:
            if key not in cfg[section]:
                missing.append(f"{section}.{key}")
    if missing:
        logger.error("config.json is missing required fields: %s", ", ".join(missing))
        sys.exit(1)
    return cfg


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
    # Inject the resources directory path (forward slashes required by Qt QSS url())
    resources_dir = os.path.join(PROJECT_ROOT, "hmi", "resources").replace("\\", "/")
    qss = qss.replace("{resources_dir}", resources_dir)
    for key, value in theme.items():
        qss = qss.replace("{" + key + "}", value)
    return qss


def main() -> None:
    logger.info("=== Machine HMI starting ===")

    cfg = load_config()
    plc_cfg   = cfg["plc"]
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

    # Alarm bits and description strings.
    # Tags can be set either in hmi.alarms (legacy) or directly on the
    # diagram's alarm_indicator object.  The diagram object takes precedence
    # when its bit_tag field is non-empty.  Having a bit_tag on the diagram
    # indicator implicitly enables the alarm system so the operator does not
    # need to separately set hmi.alarms.enabled.
    alarm_cfg = hmi_cfg.get("alarms", {})
    _ai_cfg = diagram_cfg.get("alarm_indicator", {})
    if _ai_cfg.get("bit_tag"):
        alarm_cfg = dict(alarm_cfg)
        alarm_cfg["bit_tag"]         = _ai_cfg["bit_tag"]
        alarm_cfg["description_tag"] = _ai_cfg.get("description_tag",
                                                    alarm_cfg.get("description_tag", ""))
        alarm_cfg["count"]           = _ai_cfg.get("count", alarm_cfg.get("count", 50))
        alarm_cfg["enabled"] = True  # diagram bit_tag implies monitoring intent
    if alarm_cfg.get("enabled"):
        _base_bit = alarm_cfg.get("bit_tag", "Program:MainProgram.Alarm")
        _base_str = alarm_cfg.get("description_tag", "Program:MainProgram.AlarmDescription")
        _count = int(alarm_cfg.get("count", 50))
        # Normalise so MainWindow reads the same resolved values, not raw config
        alarm_cfg = dict(alarm_cfg)
        alarm_cfg["bit_tag"] = _base_bit
        alarm_cfg["description_tag"] = _base_str
        alarm_cfg["count"] = _count
        # Register each indexed element so PLCClient groups them into a single
        # plc.Read(base, count) array call.  Do NOT add the bare base tag
        # (e.g. Alarm without [n]): reading an unindexed BOOL-array tag inside
        # a mixed Multi-Service Request confuses pylogix and causes the entire
        # scalar batch to return None.
        for _i in range(_count):
            _t = f"{_base_bit}[{_i}]"
            if _t not in bit_names:
                bit_names.append(_t)
            _t = f"{_base_str}[{_i}]"
            if _t not in string_names:
                string_names.append(_t)
    else:
        alarm_cfg = {}

    # Camera-strip refresh trigger tag (BOOL read, oneshot from PLC)
    camera_trigger_tag = hmi_cfg.get("camera_strip_trigger_tag", "")
    if camera_trigger_tag and camera_trigger_tag not in bit_names:
        bit_names.append(camera_trigger_tag)

    # Camera vision-status tags (one per camera, BOOL reads)
    camera_status_tags: dict = hmi_cfg.get("camera_status_tags", {})
    for tag in camera_status_tags.values():
        if tag and tag not in bit_names:
            bit_names.append(tag)

    # Bypass mode state tag (BOOL read)
    bypass_state_tag = hmi_cfg.get("bypass_state_tag", "")
    if bypass_state_tag and bypass_state_tag not in bit_names:
        bit_names.append(bypass_state_tag)

    # Batch report trigger tag (BOOL read, oneshot)
    batch_report_cfg = hmi_cfg.get("batch_report", {})
    batch_end_tag = batch_report_cfg.get("trigger_tag", "")
    if batch_end_tag and batch_end_tag not in bit_names:
        bit_names.append(batch_end_tag)
    # Also register any PLC tags referenced in the report rows
    for row in batch_report_cfg.get("rows", []):
        for t in ([row.get("tag")] + list(row.get("vars", {}).values())):
            if t and t not in bit_names and t not in dint_names and t not in string_names:
                dint_names.append(t)

    # Recipe tags — LoadedRecipe (DINT) + per-recipe Name (STRING) and
    # Number/IV3_Program/VS1_Program/VS2_Program (DINT) for each slot
    recipes_cfg = hmi_cfg.get("recipes", {})
    if recipes_cfg.get("enabled", False):
        _loaded_tag = recipes_cfg.get("loaded_tag", "Program:MainProgram.LoadedRecipe")
        _base       = recipes_cfg.get("base_tag",   "Program:MainProgram.Recipes")
        _rcnt       = int(recipes_cfg.get("count", 50))
        if _loaded_tag not in dint_names:
            dint_names.append(_loaded_tag)
        for _i in range(_rcnt):
            _name_tag = f"{_base}[{_i}].Name"
            if _name_tag not in string_names:
                string_names.append(_name_tag)
            for _field in ("Number", "IV3_Program", "VS1_Program", "VS2_Program"):
                _tag = f"{_base}[{_i}].{_field}"
                if _tag not in dint_names:
                    dint_names.append(_tag)
        logger.info(
            "Registered %d recipe tags (%d slots)", 1 + _rcnt * 5, _rcnt
        )

    # ------------------------------------------------------------------
    # 1. User manager + audit logger
    # ------------------------------------------------------------------
    user_manager = UserManager()
    audit_logger = AuditLogger()
    logger.info(
        "UserManager loaded — %d user(s), auto-logout %ds",
        len(user_manager.get_all_users()),
        user_manager.auto_logout_seconds,
    )

    # ------------------------------------------------------------------
    # 2. Photo manager
    # ------------------------------------------------------------------
    photo_manager = PhotoManager(
        watch_directory=photo_cfg["watch_directory"],
        filename_pattern=photo_cfg.get("filename_pattern", ""),
        max_photos=photo_cfg.get("max_photos_displayed", 200),
    )

    # ------------------------------------------------------------------
    # 3. Photo cleanup worker (optional)
    # ------------------------------------------------------------------
    cleanup_worker: Optional[CleanupWorker] = None
    cleanup_cfg = cfg.get("photo_cleanup", {})
    if cleanup_cfg.get("enabled", False):
        folder_cfgs: dict = {}
        for folder_name, folder_dict in cleanup_cfg.get("folders", {}).items():
            folder_cfgs[folder_name] = FolderCleanupConfig.from_dict(folder_dict)
        if folder_cfgs:
            cleanup_worker = CleanupWorker(
                base_directory=photo_cfg["watch_directory"],
                folder_configs=folder_cfgs,
                interval_seconds=float(cleanup_cfg.get("interval_seconds", 15)),
                min_age_seconds=float(cleanup_cfg.get("min_age_seconds", 4)),
            )
            cleanup_worker.start()
            logger.info(
                "CleanupWorker started — %d folder(s) under %s",
                len(folder_cfgs), photo_cfg["watch_directory"],
            )

    # ------------------------------------------------------------------
    # 4. Qt application
    # ------------------------------------------------------------------
    app = QApplication(sys.argv)
    app.setApplicationName(hmi_cfg.get("title", "Machine HMI"))

    theme = hmi_cfg.get("theme", {})
    stylesheet = build_stylesheet(theme)
    if stylesheet:
        app.setStyleSheet(stylesheet)

    # ------------------------------------------------------------------
    # 5. PLC write callback
    # ------------------------------------------------------------------
    plc_client = PLCClient(
        ip_address=plc_cfg["ip_address"],
        slot=plc_cfg.get("slot", 0),
    )

    def write_tag(tag: str, value: Any) -> bool:
        """Called from the GUI thread when the user writes a tag. Returns True on success."""
        ok = plc_client.write_tag(tag, value)
        if not ok:
            logger.warning("Write failed: %s = %r", tag, value)
        return ok

    # ------------------------------------------------------------------
    # 6. MainWindow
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
        camera_status_tags=camera_status_tags,
        bypass_write_tag=hmi_cfg.get("bypass_write_tag", ""),
        bypass_state_tag=bypass_state_tag,
        user_manager=user_manager,
        audit_logger=audit_logger,
        plc_client=plc_client,
        batch_report_cfg=batch_report_cfg if batch_report_cfg else None,
        photo_export_limit=photo_cfg.get("photo_export_limit", 1000),
        alarm_cfg=alarm_cfg if alarm_cfg else None,
        recipes_cfg=recipes_cfg if recipes_cfg.get("enabled") else None,
    )

    # ------------------------------------------------------------------
    # 7. PLC poller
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

    logger.info("HMI ready — PLC: %s", plc_cfg["ip_address"])

    # ------------------------------------------------------------------
    # 8. Run event loop
    # ------------------------------------------------------------------
    exit_code = app.exec_()

    # ------------------------------------------------------------------
    # 9. Cleanup
    # ------------------------------------------------------------------
    logger.info("Shutting down…")
    if cleanup_worker is not None:
        cleanup_worker.stop()
        cleanup_worker.wait(3000)
    poller.stop()
    poller.wait(3000)
    plc_client.close()
    logger.info("=== Machine HMI stopped ===")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
