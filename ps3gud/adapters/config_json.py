"""ConfigStore storing JSON in the per-user config directory."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from ps3gud.domain.settings import DEFAULTS

log = logging.getLogger(__name__)


class SecretStore(Protocol):
    def get_console_password(self) -> str | None: ...

    def set_console_password(self, password: str) -> None: ...


APP_DIR_NAME = "PS3GameUpdateDownloader"
# stored in the OS keyring, never in the JSON file
_SECRET_KEYS = ("proxy_user", "proxy_pass")
# Never remembered across sessions (a webMAN install is risky): always starts off.
_SESSION_KEYS = ("console_webman_install",)
_CONSOLE_KEY = "console_pass"


def user_config_dir(app_name: str = APP_DIR_NAME) -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / app_name


class JsonConfigStore:
    """JSON settings file. ``secrets`` (optional) holds ``console_pass`` in the keyring:
    a plain-text value found in an old file is moved there on load."""

    def __init__(
        self,
        path: Path | str | None = None,
        legacy_path: Path | str | None = "./config.json",
        secrets: SecretStore | None = None,
    ) -> None:
        self.path = Path(path) if path else user_config_dir() / "config.json"
        self._legacy = Path(legacy_path) if legacy_path else None
        self._secrets = secrets
        self._known_console_pass: str | None = None
        self.migrated_from: Path | None = None
        self._migrate()

    def _migrate(self) -> None:
        if self.path.exists() or not self._legacy or not self._legacy.is_file():
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self._legacy, self.path)
            self.migrated_from = self._legacy
            log.info("Migrated config %s -> %s", self._legacy, self.path)
        except OSError as exc:
            log.warning("Config migration failed: %s", exc)

    def load(self) -> dict[str, Any]:
        cfg = dict(DEFAULTS)
        stored = self._read_stored()
        cfg.update(stored)
        for key in _SESSION_KEYS:
            cfg[key] = DEFAULTS[key]
        if self._secrets is not None:
            self._resolve_console_pass(cfg, stored)
        log.info("Config loaded from %s", self.path)
        return cfg

    def _read_stored(self) -> dict[str, Any]:
        if not self.path.is_file():
            log.info("No config file, using defaults")
            return {}
        try:
            stored = json.loads(self.path.read_text(encoding="utf8"))
            if not isinstance(stored, dict):
                raise ValueError("config root is not an object")
        except (OSError, ValueError) as exc:
            log.error("Config file corrupt (%s); backing up and using defaults", exc)
            with contextlib.suppress(OSError):
                os.replace(self.path, self.path.with_name(self.path.name + ".corrupt"))
            return {}
        return stored

    def _resolve_console_pass(self, cfg: dict[str, Any], stored: dict[str, Any]) -> None:
        """Populate ``cfg['console_pass']`` from the keyring, migrating a legacy JSON value."""
        assert self._secrets is not None
        if _CONSOLE_KEY in stored:
            legacy = str(stored[_CONSOLE_KEY] or "")
            try:
                self._secrets.set_console_password(legacy)
            except Exception as exc:  # noqa: BLE001 - keep the value rather than lose it
                log.warning("Console password migration skipped (%s); kept in config file", exc)
                cfg[_CONSOLE_KEY] = legacy
                return
            self._write({k: v for k, v in stored.items() if k != _CONSOLE_KEY})
            log.info("Moved console password from the config file to the keyring")
            cfg[_CONSOLE_KEY] = self._known_console_pass = legacy
            return
        value = self._secrets.get_console_password()
        cfg[_CONSOLE_KEY] = self._known_console_pass = value or ""
        if value is None:
            self._known_console_pass = None  # keyring unreadable: write again on next save

    def save(self, config: Mapping[str, Any]) -> None:
        data = {k: v for k, v in config.items() if k not in _SECRET_KEYS + _SESSION_KEYS}
        if self._secrets is None:
            if _CONSOLE_KEY in config:  # no keyring available: legacy plain-text behaviour
                data[_CONSOLE_KEY] = config[_CONSOLE_KEY]
        else:
            data.pop(_CONSOLE_KEY, None)
            password = config.get(_CONSOLE_KEY)
            if password is not None and password != self._known_console_pass:
                self._secrets.set_console_password(password)  # raises if keyring is unusable
                self._known_console_pass = password
        self._write(data)

    def _write(self, data: Mapping[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(
            json.dumps(dict(data), sort_keys=True, indent=4, ensure_ascii=False), encoding="utf8"
        )
        os.replace(tmp, self.path)
        log.info("Config saved to %s", self.path)
