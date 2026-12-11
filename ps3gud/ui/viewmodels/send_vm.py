"""Upload downloaded PKGs to the console (optionally trigger a webMAN install)."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal

from ps3gud.domain.models import (
    INSTALL_ALREADY,
    INSTALL_FAILED,
    INSTALL_INSTALLED,
    INSTALL_INSTALLING,
    INSTALL_NOT_CONFIRMED,
    INSTALL_NOT_STARTED,
    INSTALL_WAITING,
    UPLOAD_ON_CONSOLE,
    UPLOAD_UPLOADED,
    InstallStatus,
    UploadProgress,
    UploadResult,
    summarize_send,
)
from ps3gud.ui.viewmodels.base import BaseViewModel, Translate
from ps3gud.ui.workers import BackgroundTask


class SendViewModel(BaseViewModel):
    filesChanged = Signal()
    fileProgress = Signal(object, object, object)  # local Path, done, total
    fileResult = Signal(object, bool, str)  # local Path, ok, text
    webmanDetected = Signal(bool)
    fileState = Signal(object, str, str)  # local Path, state, translated text
    sendFinished = Signal(int, int)  # ok, failed
    restartSuggested = Signal()  # an install was not confirmed
    stillInstalling = Signal(object)  # local Path: ask "keep waiting / stop queue"
    stillInstallingClosed = Signal()  # the prompt timed out (default: keep waiting)

    def __init__(
        self,
        sender_factory: Callable[[bool], Any],
        webman_probe: Callable[[], bool],
        config: dict[str, Any],
        *,
        tr: Translate | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(tr, parent)
        self._factory = sender_factory
        self._probe = webman_probe
        self.config = config
        self._task = BackgroundTask(self)
        self._detect = BackgroundTask(self)
        self._task.progress.connect(self._on_progress)
        self._task.finished.connect(self._on_done)
        self._task.failed.connect(self._on_failed)
        self._task.runningChanged.connect(self.busyChanged)
        self._detect.finished.connect(self._on_detect)
        self._detect.failed.connect(lambda _e: self.webmanDetected.emit(False))
        self.files: list[Path] = []
        self.webman = False
        self.prompt_timeout = 120.0  # no answer in this time -> keep waiting
        self._answer = threading.Event()
        self._keep = True

    @property
    def busy(self) -> bool:
        return self._task.running

    # ---- file list ----------------------------------------------------------------------

    def set_files(self, paths: Iterable[Path | str]) -> None:
        self.files = []
        self.add_files(paths)

    def add_files(self, paths: Iterable[Path | str]) -> None:
        for p in map(Path, paths):
            if p not in self.files and p.is_file():
                self.files.append(p)
        self.filesChanged.emit()

    def discover(self, download_dir: str | Path, known: Iterable[Path] = ()) -> None:
        """Files downloaded this session, else every ``*.pkg`` below the download dir."""
        found = list(known)
        if not found:
            root = Path(download_dir)
            found = sorted(root.rglob("*.pkg")) if root.is_dir() else []
        self.set_files(found)

    # ---- webMAN ------------------------------------------------------------------------

    def detect_webman(self) -> None:
        self._detect.start(lambda _e, _c: bool(self._probe()))

    def _on_detect(self, found: bool) -> None:
        self.webman = bool(found)
        self.webmanDetected.emit(self.webman)

    # ---- upload --------------------------------------------------------------------------

    def start(
        self,
        paths: list[Path] | None = None,
        install: bool = False,
        delete_after: bool = False,
    ) -> bool:
        files = list(paths if paths is not None else self.files)
        if self.busy or not files:
            return False
        install = bool(install and self.webman)
        self.config["console_webman_install"] = install
        self.config["console_webman_delete_pkg"] = bool(delete_after)

        def work(emit, cancel: threading.Event):  # noqa: ANN001, ANN202
            sender = self._factory(install)
            keep = (lambda path: self._ask_keep_waiting(path, cancel)) if install else None
            if keep is None:
                return sender.send(files, emit, cancel, install, delete_after)
            return sender.send(files, emit, cancel, install, delete_after, keep)

        return self._task.start(work)

    def cancel(self) -> None:
        self._task.cancel()
        self._answer.set()  # a pending prompt means "stop"
        self._keep = False

    def answer_still_installing(self, keep_waiting: bool) -> None:
        """GUI -> worker: answer to ``stillInstalling``."""
        self._keep = bool(keep_waiting)
        self._answer.set()

    def _ask_keep_waiting(self, path: Path, cancel: threading.Event) -> bool:
        """Worker thread: block (without blocking the GUI) until the user answers."""
        self._answer.clear()
        self._keep = True
        self.stillInstalling.emit(path)
        answered = self._answer.wait(self.prompt_timeout)
        if cancel.is_set():
            return False
        if not answered:
            self.stillInstallingClosed.emit()
            return True
        return self._keep

    def _on_progress(self, ev: UploadProgress | InstallStatus) -> None:
        if isinstance(ev, InstallStatus):
            self.fileState.emit(ev.local_path, ev.state, self.state_text(ev))
        else:
            self.fileProgress.emit(ev.local_path, ev.bytes_done, ev.bytes_total)

    def state_text(self, ev: InstallStatus) -> str:
        s = ev.state
        if s == UPLOAD_UPLOADED:
            return self.t("window_send_state_uploaded")
        if s == INSTALL_INSTALLING:
            return self.t("window_send_state_installing", _fmt_elapsed(ev.elapsed))
        if s == INSTALL_INSTALLED:
            if ev.version:
                return self.t("window_send_state_installed", ev.version)
            return self.t("window_send_state_installed_unverified")
        if s == INSTALL_FAILED:
            return self.t("window_send_state_failed", ev.error or "?")
        key = {
            INSTALL_WAITING: "waiting",
            INSTALL_NOT_CONFIRMED: "not_confirmed",
            INSTALL_ALREADY: "already_installed",
            INSTALL_NOT_STARTED: "not_started",
            UPLOAD_ON_CONSOLE: "on_console",
        }.get(s)
        return self.t(f"window_send_state_{key}") if key else s

    def _on_done(self, results: list[UploadResult]) -> None:
        for r in results:
            if r.ok:
                text = self._final_text(r)
            elif r.not_started:
                text = self.t("window_send_state_not_started")
            else:
                text = self.t("window_send_failed", r.error or "?")
                self.log.error("%s: %s", r.local_path.name, r.error)
            self.fileResult.emit(r.local_path, r.ok, text)
        s = summarize_send(results)
        if s.unconfirmed:
            self.fail(self.t("window_send_restart_suggest"))
            self.restartSuggested.emit()
        if any(r.install_state for r in results):
            self.say(
                self.t(
                    "window_send_summary",
                    s.installed,
                    s.already_installed,
                    s.skipped,
                    s.not_started,
                    s.unconfirmed,
                    s.failed,
                )
            )
        else:
            self.say(self.t("window_send_done", s.uploaded, s.failed))
        self.sendFinished.emit(s.uploaded, s.failed)

    def _final_text(self, r: UploadResult) -> str:
        if not r.install_state:
            if r.upload_skipped:
                return self.t("window_send_state_on_console")
            return self.t("window_send_ok")
        return self.state_text(
            InstallStatus(
                r.local_path, r.install_state, version=r.installed_version, error=r.install_error
            )
        )

    def _on_failed(self, exc: BaseException) -> None:
        self.fail(self.t("window_send_failed", exc))
        self.sendFinished.emit(0, len(self.files))

    def wait(self) -> None:
        for t in (self._task, self._detect):
            t.cancel()
            t.wait(3000)


def _fmt_elapsed(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"
