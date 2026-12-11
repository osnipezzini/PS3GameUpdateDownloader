"""Console power controls (restart / hard reboot / shut down) off the GUI thread."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Signal

from ps3gud.ui.viewmodels.base import BaseViewModel, Translate
from ps3gud.ui.workers import BackgroundTask

ACTIONS = ("restart", "hard", "shutdown")


class PowerViewModel(BaseViewModel):
    powerSent = Signal(str)  # action

    def __init__(
        self,
        power_factory: Callable[[str], Any],  # host -> ConsolePowerControl
        config: dict[str, Any],
        *,
        tr: Translate | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(tr, parent)
        self._factory = power_factory
        self.config = config
        self._task = BackgroundTask(self)
        self._task.finished.connect(self._on_done)
        self._task.failed.connect(self._on_failed)
        self._task.runningChanged.connect(self.busyChanged)
        self._action = ""

    @property
    def busy(self) -> bool:
        return self._task.running

    def host(self) -> str:
        return str(self.config.get("console_host", "") or "").strip()

    @property
    def available(self) -> bool:
        return bool(self.host()) and not self.busy

    def run(self, action: str, host: str | None = None) -> bool:
        host = (host or self.host()).strip()
        if action not in ACTIONS or self.busy:
            return False
        if not host:
            self.fail(self.t("window_console_nohost"))
            return False
        self._action = action

        def work(_emit, _cancel: threading.Event):  # noqa: ANN001, ANN202
            power = self._factory(host)
            if action == "restart":
                power.restart("soft")
            elif action == "hard":
                power.hard_reboot()
            else:
                power.shutdown()
            return action

        return self._task.start(work)

    def _on_done(self, action: str) -> None:
        self.say(self.t(f"window_console_sent_{action}"))
        self.powerSent.emit(action)

    def _on_failed(self, exc: BaseException) -> None:
        self.fail(self.t("window_console_failed", exc))

    def wait(self) -> None:
        self._task.wait(3000)
