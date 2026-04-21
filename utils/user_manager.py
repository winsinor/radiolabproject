"""
UserManager — local user account storage and authentication.

Accounts are stored in users.json at the project root.
Passwords are stored as SHA-256 hashes (one-way, not reversible).

Roles (ascending privilege):
    DEFAULT    = 0  view-only, can edit string fields
    SUPERVISOR = 1  select/load recipes, start/stop/end batch
    MECHANIC   = 2  create/modify recipes
    ADMIN      = 3  edit diagram/config, manage users, exit app
"""

import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

logger = logging.getLogger("hmi.user_manager")

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USERS_FILE = os.path.join(_PROJECT_ROOT, "users.json")


class Role:
    DEFAULT    = 0
    SUPERVISOR = 1
    MECHANIC   = 2
    ADMIN      = 3

    _NAMES = {0: "Default", 1: "Supervisor", 2: "Mechanic", 3: "Admin"}
    _FROM_STR = {"default": 0, "supervisor": 1, "mechanic": 2, "admin": 3}

    @classmethod
    def name(cls, role: int) -> str:
        return cls._NAMES.get(role, "Unknown")

    @classmethod
    def from_string(cls, s: str) -> int:
        return cls._FROM_STR.get(str(s).lower(), cls.DEFAULT)

    @classmethod
    def to_string(cls, role: int) -> str:
        return {0: "default", 1: "supervisor", 2: "mechanic", 3: "admin"}.get(role, "default")

    @classmethod
    def all_names(cls) -> List[str]:
        return ["Default", "Supervisor", "Mechanic", "Admin"]


def _hash(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


@dataclass
class User:
    username: str
    password_hash: str
    role: int
    created_at: str = ""

    def check_password(self, password: str) -> bool:
        return self.password_hash == _hash(password)

    @property
    def role_name(self) -> str:
        return Role.name(self.role)


class UserManager:
    """Manages user accounts persisted in users.json."""

    def __init__(self):
        self._users: List[User] = []
        self._auto_logout_seconds: int = 300
        self._load()

    # ── persistence ──────────────────────────────────────────────────────

    def _load(self) -> None:
        if not os.path.isfile(USERS_FILE):
            logger.info("users.json not found — creating default admin account")
            self._seed_defaults()
            return
        try:
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._users = [
                User(
                    username=u["username"],
                    password_hash=u["password_hash"],
                    role=int(u.get("role", Role.DEFAULT)),
                    created_at=u.get("created_at", ""),
                )
                for u in data.get("users", [])
            ]
            self._auto_logout_seconds = int(
                data.get("settings", {}).get("auto_logout_seconds", 300)
            )
        except Exception:
            logger.exception("Failed to load users.json — seeding defaults")
            self._seed_defaults()
            return
        if not self._users:
            self._seed_defaults()

    def _save(self) -> None:
        data = {
            "users": [
                {
                    "username": u.username,
                    "password_hash": u.password_hash,
                    "role": u.role,
                    "created_at": u.created_at,
                }
                for u in self._users
            ],
            "settings": {
                "auto_logout_seconds": self._auto_logout_seconds,
            },
        }
        try:
            with open(USERS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            logger.exception("Failed to save users.json")

    def _seed_defaults(self) -> None:
        self._users = [
            User(
                username="admin",
                password_hash=_hash("admin"),
                role=Role.ADMIN,
                created_at=datetime.now().isoformat(sep=" ", timespec="seconds"),
            )
        ]
        self._save()
        logger.warning(
            "Default admin account created with password 'admin' — change immediately"
        )

    # ── authentication ────────────────────────────────────────────────────

    def authenticate(self, username: str, password: str) -> Optional[User]:
        """Return the User if credentials match, else None."""
        for u in self._users:
            if u.username.lower() == username.lower() and u.check_password(password):
                return u
        return None

    # ── queries ───────────────────────────────────────────────────────────

    def get_all_users(self) -> List[User]:
        return list(self._users)

    def get_user(self, username: str) -> Optional[User]:
        for u in self._users:
            if u.username.lower() == username.lower():
                return u
        return None

    # ── CRUD ──────────────────────────────────────────────────────────────

    def add_user(self, username: str, password: str, role: int) -> str:
        """Return empty string on success, human-readable error message on failure."""
        username = username.strip()
        if not username:
            return "Username cannot be empty."
        if "," in username:
            return "Username cannot contain commas."
        if len(username) > 32:
            return "Username too long (max 32 characters)."
        if any(u.username.lower() == username.lower() for u in self._users):
            return f"Username '{username}' already exists."
        if len(password) < 8:
            return "Password must be at least 8 characters."
        if len(password) > 32:
            return "Password must be at most 32 characters."
        self._users.append(
            User(
                username=username,
                password_hash=_hash(password),
                role=role,
                created_at=datetime.now().isoformat(sep=" ", timespec="seconds"),
            )
        )
        self._save()
        logger.info("User '%s' created (role: %s)", username, Role.name(role))
        return ""

    def delete_user(self, username: str) -> bool:
        before = len(self._users)
        self._users = [u for u in self._users if u.username != username]
        if len(self._users) < before:
            self._save()
            logger.info("User '%s' deleted", username)
            return True
        return False

    def set_password(self, username: str, new_password: str) -> str:
        """Return empty string on success, error message on failure."""
        if len(new_password) < 8:
            return "Password must be at least 8 characters."
        if len(new_password) > 32:
            return "Password must be at most 32 characters."
        for u in self._users:
            if u.username == username:
                u.password_hash = _hash(new_password)
                self._save()
                logger.info("Password changed for '%s'", username)
                return ""
        return f"User '{username}' not found."

    def set_role(self, username: str, role: int) -> bool:
        for u in self._users:
            if u.username == username:
                u.role = role
                self._save()
                return True
        return False

    # ── settings ─────────────────────────────────────────────────────────

    @property
    def auto_logout_seconds(self) -> int:
        return self._auto_logout_seconds

    @auto_logout_seconds.setter
    def auto_logout_seconds(self, value: int) -> None:
        self._auto_logout_seconds = max(60, min(3600, int(value)))
        self._save()
