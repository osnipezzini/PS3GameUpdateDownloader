"""Settings view model: validation + persistence (no widgets)."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Signal

from ps3gud.ui.viewmodels.base import BaseViewModel, Translate

KEYS = (
    "dldir",
    "verify",
    "checkIfAlreadyDownloaded",
    "checkForNewRelease",
    "storageThresholdNew",
    "currentLoc",
    "rename_pkgs",
    "add_all_updates_to_queue_automatically",
    "bypass_ssl",
    "update_titledb",
    "use_proxy",
    "proxy_ip",
    "proxy_port",
    "proxy_user",
    "proxy_pass",
    "console_host",
    "console_port",
    "console_user",
    "console_pass",
    "console_webman_install",
    "rpcs3_games_yml",
)


def keyring_available() -> bool:
    try:
        import keyring
        import keyring.backends.fail

        rings = keyring.backend.get_all_keyring()
        return not (len(rings) == 1 and isinstance(rings[0], keyring.backends.fail.Keyring))
    except Exception:  # noqa: BLE001
        return False


class SettingsViewModel(BaseViewModel):
    saved = Signal(dict)
    languageChanged = Signal(str)

    def __init__(
        self,
        config: dict[str, Any],
        save: Callable[[dict[str, Any]], None],
        set_language: Callable[[str], bool],
        languages: list[dict[str, str]],
        *,
        keyring_ok: bool = True,
        tr: Translate | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(tr, parent)
        self._config = config
        self._save = save
        self._set_language = set_language
        self.languages = languages
        self.keyring_ok = keyring_ok

    def values(self) -> dict[str, Any]:
        return {k: self._config.get(k) for k in KEYS}

    def apply(self, new: dict[str, Any]) -> bool:
        """Validate and persist. Returns False (and reports) on invalid input."""
        new = dict(new)
        dldir = str(new.get("dldir", "")).strip()
        if not dldir:
            self.fail(self.t("window_config_dldir_label"))
            return False
        try:
            os.makedirs(dldir, exist_ok=True)
            writable = os.access(dldir, os.W_OK)
        except OSError:
            writable = False
        if not writable:
            self.fail(self.t("msg_dldirNotWriteable", dldir))
            return False
        try:
            new["storageThresholdNew"] = int(new.get("storageThresholdNew", 5))
            new["console_port"] = int(new.get("console_port", 21) or 21)
        except (TypeError, ValueError):
            self.fail(self.t("window_config_storageThreshold_label"))
            return False
        if not self.keyring_ok:
            new["use_proxy"] = False
        if new.get("use_proxy") and not (new.get("proxy_ip") and new.get("proxy_port")):
            self.fail(self.t("msg_checkProxySettings"))
            return False
        new["dldir"] = dldir
        old_lang = self._config.get("currentLoc")
        try:
            self._save(new)
        except Exception as exc:  # noqa: BLE001 - keyring/disk errors
            self.fail(str(exc), fatal=True)
            return False
        self.say(self.t("msg_configFileSaved"))
        if new.get("currentLoc") != old_lang and self._set_language(new["currentLoc"]):
            self.languageChanged.emit(new["currentLoc"])
        self.saved.emit(new)
        return True
