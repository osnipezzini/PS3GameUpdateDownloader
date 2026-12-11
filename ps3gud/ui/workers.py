"""Bridge between blocking core callables and the Qt event loop.

A ``BackgroundTask`` runs ``fn(emit, cancel)`` in a ``QThreadPool`` thread.
``emit(obj)`` forwards core callbacks as the ``progress`` signal; results and
exceptions come back as ``finished`` / ``failed``. Signals emitted from the
worker thread are delivered queued to receivers living in the GUI thread, so
slots may touch widgets safely.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

Emit = Callable[[Any], None]
TaskFn = Callable[[Emit, threading.Event], Any]


class _Signals(QObject):
    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(object)


class _Job(QRunnable):
    def __init__(self, fn: TaskFn, cancel: threading.Event, signals: _Signals) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._fn, self._cancel, self._sig = fn, cancel, signals

    def run(self) -> None:  # worker thread
        try:
            result = self._fn(self._sig.progress.emit, self._cancel)
        except BaseException as exc:  # noqa: BLE001 - forwarded to the GUI thread
            logging.getLogger(__name__).debug("task failed", exc_info=True)
            self._sig.failed.emit(exc)
        else:
            self._sig.finished.emit(result)


class BackgroundTask(QObject):
    """One reusable background slot: at most one run at a time."""

    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(object)
    runningChanged = Signal(bool)

    def __init__(self, parent: QObject | None = None, pool: QThreadPool | None = None) -> None:
        super().__init__(parent)
        self._pool = pool or QThreadPool.globalInstance()
        self._signals = _Signals(self)
        self._signals.progress.connect(self.progress)
        self._signals.finished.connect(self._on_finished)
        self._signals.failed.connect(self._on_failed)
        self._cancel = threading.Event()
        self._job: _Job | None = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def start(self, fn: TaskFn) -> bool:
        if self._running:
            return False
        self._cancel = threading.Event()
        self._job = _Job(fn, self._cancel, self._signals)
        self._set_running(True)
        self._pool.start(self._job)
        return True

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, msecs: int = 5000) -> None:
        self._pool.waitForDone(msecs)

    def _set_running(self, value: bool) -> None:
        if self._running != value:
            self._running = value
            self.runningChanged.emit(value)

    @Slot(object)
    def _on_finished(self, result: Any) -> None:
        self._set_running(False)
        self.finished.emit(result)

    @Slot(object)
    def _on_failed(self, exc: Any) -> None:
        self._set_running(False)
        self.failed.emit(exc)


class _LogEmitter(QObject):
    record = Signal(int, str)


class QtLogHandler(logging.Handler):
    """``logging.Handler`` that re-emits records as a Qt signal (thread safe)."""

    def __init__(self, level: int = logging.INFO) -> None:
        super().__init__(level)
        self.emitter = _LogEmitter()
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))

    @property
    def record(self) -> Signal:
        return self.emitter.record

    def emit(self, record: logging.LogRecord) -> None:
        with contextlib.suppress(RuntimeError):  # emitter already destroyed at shutdown
            self.emitter.record.emit(record.levelno, self.format(record))
