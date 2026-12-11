"""Self-update view model: manual update check plus download/stage/install in the background."""

from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import Signal

from ps3gud.ports.errors import DownloadCancelledError
from ps3gud.ui.viewmodels.base import BaseViewModel, Translate
from ps3gud.ui.workers import BackgroundTask
from ps3gud.usecases.self_update import SelfUpdateError


def format_size(n: float) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.2f}{unit}"
        n /= 1024
    return ""


class UpdateViewModel(BaseViewModel):
    progress = Signal(object, object)  # bytes done, bytes total
    statusText = Signal(str)
    checked = Signal(object)  # ReleaseCheck from a manual check
    readyToQuit = Signal()  # helper started: the app should exit now
    installFinished = Signal(bool)  # False on failure/cancel

    def __init__(
        self, checker: Any, updater: Any, *, tr: Translate | None = None, parent=None
    ) -> None:  # noqa: ANN001
        super().__init__(tr, parent)
        self._checker, self._updater = checker, updater
        self._check_task = BackgroundTask(self)
        self._check_task.finished.connect(self.checked)
        self._check_task.failed.connect(lambda e: self.fail(self.t("window_update_check_failed")))
        self._task = BackgroundTask(self)
        self._task.progress.connect(self._on_progress)
        self._task.finished.connect(self._on_done)
        self._task.failed.connect(self._on_failed)
        self._task.runningChanged.connect(self.busyChanged)

    @property
    def can_self_install(self) -> bool:
        return bool(self._updater and self._updater.can_self_install)

    @property
    def busy(self) -> bool:
        return self._task.running

    def check_now(self) -> None:
        if self._checker is not None:
            self._check_task.start(lambda _e, _c: self._checker.check())

    def start(self, check: Any) -> bool:
        if not self.can_self_install:
            return False

        def job(emit, cancel):  # noqa: ANN001, ANN202
            staged = self._updater.prepare(check, lambda d, t: emit((d, t)), cancel)
            emit("verified")
            self._updater.install(staged, pid=os.getpid())
            return staged

        return self._task.start(job)

    def cancel(self) -> None:
        self._task.cancel()

    def _on_progress(self, ev: Any) -> None:
        if ev == "verified":
            self.statusText.emit(self.t("window_update_verifying"))
            return
        done, total = ev
        self.progress.emit(done, total)
        self.statusText.emit(
            self.t("window_update_downloading", format_size(done), format_size(total))
        )

    def _on_done(self, _staged: Any) -> None:
        self.statusText.emit(self.t("window_update_restarting"))
        self.installFinished.emit(True)
        self.readyToQuit.emit()

    def _on_failed(self, exc: BaseException) -> None:
        if isinstance(exc, DownloadCancelledError):
            self.say(self.t("window_update_cancelled"))
        else:
            reason = (
                str(exc.args[0]) if isinstance(exc, SelfUpdateError) and exc.args else str(exc)
            )
            key = f"window_update_err_{reason}"
            text = self.t(key)
            self.fail(self.t("window_update_failed", text if text != key else reason))
        self.installFinished.emit(False)
