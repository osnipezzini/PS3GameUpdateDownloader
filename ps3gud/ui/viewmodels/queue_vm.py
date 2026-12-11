"""Download queue view model: list management, progress, cancellation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal

from ps3gud.domain.models import (
    DownloadProgress,
    DownloadTask,
    Patch,
    QueueFinished,
    TaskFailed,
    TaskFinished,
    TaskSkipped,
    TaskStarted,
)
from ps3gud.ui.viewmodels.base import BaseViewModel, Translate
from ps3gud.ui.workers import BackgroundTask


class QueueViewModel(BaseViewModel):
    queueChanged = Signal()
    taskStatus = Signal(str, str)  # code, status text
    taskProgress = Signal(str, object, object, float)  # code, done, total, speed
    overall = Signal(int, int)  # current index, total
    fileDownloaded = Signal(object)  # Path
    queueFinished = Signal(object)  # QueueFinished

    def __init__(self, queue: Any, *, tr: Translate | None = None, parent=None) -> None:  # noqa: ANN001
        super().__init__(tr, parent)
        self.queue = queue
        self._task = BackgroundTask(self)
        self._task.progress.connect(self._on_event)
        self._task.finished.connect(self._on_finished)
        self._task.failed.connect(self._on_failed)
        self._task.runningChanged.connect(self.busyChanged)
        self.status: dict[str, str] = {}
        self.downloaded: list[Path] = []

    @property
    def busy(self) -> bool:
        return self._task.running

    @property
    def tasks(self) -> list[DownloadTask]:
        return self.queue.tasks

    def total_size(self) -> int:
        return self.queue.total_size()

    # ---- list management ------------------------------------------------------------

    def add(self, patch: Patch, title: str | None = None) -> bool:
        task = self.queue.add(patch, title)
        if task is not None:
            self.queueChanged.emit()
        return task is not None

    def remove(self, code: str) -> None:
        if self.busy:
            return
        self.queue.remove(code)
        self.status.pop(code, None)
        self.queueChanged.emit()

    def clear(self) -> None:
        if not self.busy:
            self.queue.clear()
            self.status.clear()
            self.queueChanged.emit()

    def move_up(self, code: str) -> None:
        if not self.busy:
            self.queue.move_up(code)
            self.queueChanged.emit()

    def move_down(self, code: str) -> None:
        if not self.busy:
            self.queue.move_down(code)
            self.queueChanged.emit()

    def export(self, path: str) -> bool:
        try:
            self.queue.export_jdownloader(path)
        except OSError as exc:
            self.fail(str(exc))
            return False
        self.say(self.t("window_msgBox_queueExported_label", path))
        return True

    # ---- execution ----------------------------------------------------------------------

    def start(self) -> bool:
        if self.busy or len(self.queue) == 0:
            return False
        self.say(self.t("msg_startingDownloads"))
        self.status.clear()
        return self._task.start(lambda emit, cancel: self.queue.run(emit, cancel))

    def cancel(self) -> None:
        self._task.cancel()

    def _set_status(self, code: str, text: str) -> None:
        self.status[code] = text
        self.taskStatus.emit(code, text)

    def _on_event(self, ev: Any) -> None:
        if isinstance(ev, TaskStarted):
            self.overall.emit(ev.index, ev.total)
            self.say(self.t("msg_startSingleDownload", ev.index, ev.total))
            self._set_status(ev.task.code, "...")
        elif isinstance(ev, DownloadProgress):
            self.taskProgress.emit(ev.task.code, ev.bytes_done, ev.bytes_total, ev.speed)
        elif isinstance(ev, TaskSkipped):
            key = (
                "msg_alreadyDownloadedVerify"
                if ev.reason.endswith("verified")
                else "msg_alreadyDownloadedNoVerify"
            )
            dest = ev.task.dest
            self.say(self.t(key, dest.name if dest else ev.task.code))
            self._set_status(ev.task.code, "100%")
            if dest is not None:
                self.downloaded.append(dest)
                self.fileDownloaded.emit(dest)
            self.queueChanged.emit()
        elif isinstance(ev, TaskFinished):
            key = "msg_verifySuccess" if ev.verified else "msg_noVerify"
            self.say(self.t(key, ev.path.name))
            self._set_status(ev.task.code, "100%")
            self.downloaded.append(ev.path)
            self.fileDownloaded.emit(ev.path)
            self.queueChanged.emit()
        elif isinstance(ev, TaskFailed):
            self._set_status(ev.task.code, "!")
            if ev.reason == "verify":
                self.fail(self.t("msg_verifyFailure", ev.task.code))
            elif ev.reason == "disk_space":
                self.fail(self.t("msg_notEnoughDiskSpace"))
            elif ev.reason == "threshold":
                self.fail(self.t("msg_spaceBelowThreshold", ev.error))
            else:
                self.fail(f"{ev.task.code}: {ev.error}")
        elif isinstance(ev, QueueFinished):
            self.say(self.t("msg_finishedDownload", ev.finished + ev.skipped))

    def _on_finished(self, result: QueueFinished) -> None:
        self.queueChanged.emit()
        self.queueFinished.emit(result)

    def _on_failed(self, exc: BaseException) -> None:
        self.fail(f"{type(exc).__name__}: {exc}", fatal=True)
        self.queueChanged.emit()

    def wait(self) -> None:
        self._task.cancel()
        self._task.wait(5000)
