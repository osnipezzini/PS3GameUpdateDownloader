"""Download queue: ordering, de-duplication and sequential, cancellable execution."""

from __future__ import annotations

import logging
import shutil
import threading
import time
import urllib.parse
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ps3gud.domain.models import (
    DownloadEvent,
    DownloadProgress,
    DownloadTask,
    Patch,
    QueueFinished,
    TaskFailed,
    TaskFinished,
    TaskSkipped,
    TaskStarted,
)
from ps3gud.domain.settings import DEFAULTS, filter_illegal_chars
from ps3gud.ports.errors import ChecksumMismatchError, DownloadCancelledError, DownloadError
from ps3gud.ports.protocols import Downloader

log = logging.getLogger(__name__)

EventCb = Callable[[DownloadEvent], None]
_PROGRESS_INTERVAL = 0.1  # seconds between progress events


def folder_name(title: str, title_id: str) -> str:
    return filter_illegal_chars(f"{title}_[{title_id}]")


def pkg_filename(title: str, patch: Patch) -> str:
    return filter_illegal_chars(f"{title}_[{patch.title_id}]_{patch.version}.pkg")


class DownloadQueue:
    def __init__(
        self,
        downloader: Downloader,
        settings: Callable[[], Mapping[str, Any]] = lambda: DEFAULTS,
    ) -> None:
        self._dl = downloader
        self._settings = settings
        self._tasks: list[DownloadTask] = []
        self._lock = threading.RLock()

    # ---- queue management ---------------------------------------------------

    @property
    def tasks(self) -> list[DownloadTask]:
        with self._lock:
            return list(self._tasks)

    def __len__(self) -> int:
        return len(self._tasks)

    def contains(self, code: str) -> bool:
        with self._lock:
            return any(t.code == code for t in self._tasks)

    def add(self, patch: Patch, title: str | None = None) -> DownloadTask | None:
        """Queue a patch. Returns None if it is already queued."""
        with self._lock:
            if self.contains(patch.code):
                return None
            task = DownloadTask(patch=patch, title=title or patch.title or patch.title_id)
            self._tasks.append(task)
            return task

    def remove(self, code: str) -> None:
        with self._lock:
            self._tasks = [t for t in self._tasks if t.code != code]

    def clear(self) -> None:
        with self._lock:
            self._tasks.clear()

    def _index(self, code: str) -> int:
        for i, t in enumerate(self._tasks):
            if t.code == code:
                return i
        raise KeyError(code)

    def move_up(self, code: str) -> None:
        with self._lock:
            i = self._index(code)
            if i > 0:
                self._tasks[i - 1], self._tasks[i] = self._tasks[i], self._tasks[i - 1]

    def move_down(self, code: str) -> None:
        with self._lock:
            i = self._index(code)
            if i < len(self._tasks) - 1:
                self._tasks[i + 1], self._tasks[i] = self._tasks[i], self._tasks[i + 1]

    def total_size(self) -> int:
        with self._lock:
            return sum(t.size for t in self._tasks)

    # ---- paths ----------------------------------------------------------------

    def destination(self, task: DownloadTask) -> Path:
        cfg = self._settings()
        folder = Path(cfg["dldir"]) / folder_name(task.title, task.title_id)
        if cfg.get("rename_pkgs", True):
            name = pkg_filename(task.title, task.patch)
        else:
            name = filter_illegal_chars(Path(urllib.parse.urlparse(task.patch.url).path).name)
        return folder / name

    # ---- export ---------------------------------------------------------------

    def export_jdownloader(self, export_file: Path | str) -> None:
        """Write the queue as a JDownloader link list (legacy ``exportQueue``)."""
        by_game: dict[str, list[DownloadTask]] = {}
        for t in self.tasks:
            by_game.setdefault(t.title_id, []).append(t)
        out: list[str] = []
        for tid, tasks in by_game.items():
            title = tasks[0].title
            out.append(f"{title} [{tid}]:\n\n")
            folder = urllib.parse.quote(folder_name(title, tid))
            for t in tasks:
                fname = urllib.parse.quote(pkg_filename(title, t.patch))
                out.append(f"\t{t.patch.url}#folder={folder}#name={fname}\n")
            out.append("\n")
        Path(export_file).write_text("".join(out), encoding="utf8")

    # ---- execution ------------------------------------------------------------

    def run(
        self, on_event: EventCb | None = None, cancel: threading.Event | None = None
    ) -> QueueFinished:
        """Download every queued task in order (blocking; call from a worker thread).

        Finished and skipped tasks leave the queue; failed ones stay.
        """
        emit: EventCb = on_event or (lambda _e: None)
        cancel = cancel or threading.Event()
        cfg = dict(self._settings())
        verify = bool(cfg.get("verify", True))
        snapshot = self.tasks
        total = len(snapshot)
        finished = skipped = failed = 0
        cancelled = False

        for index, task in enumerate(snapshot, 1):
            if cancel.is_set():
                cancelled = True
                break
            emit(TaskStarted(task, index, total))
            dest = self.destination(task)
            task.dest = dest
            sha1 = task.patch.sha1 if verify else None

            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                failed += 1
                emit(TaskFailed(task, f"cannot create {dest.parent}: {exc}", "dir"))
                continue

            if cfg.get("checkIfAlreadyDownloaded", True) and self._dl.verify_file(
                dest, task.size, sha1
            ):
                skipped += 1
                emit(
                    TaskSkipped(
                        task, "already_downloaded_verified" if verify else "already_downloaded"
                    )
                )
                self.remove(task.code)
                continue

            free = shutil.disk_usage(dest.parent).free
            threshold = int(cfg.get("storageThresholdNew", 5)) * 1024**3
            if free < threshold:
                failed += 1
                emit(
                    TaskFailed(
                        task, f"free space below {cfg.get('storageThresholdNew')} GiB", "threshold"
                    )
                )
                continue
            if free <= task.size:
                failed += 1
                emit(TaskFailed(task, "not enough disk space", "disk_space"))
                continue

            started = time.perf_counter()
            last_emit = 0.0
            try:  # bytes already on disk from a resumed download do not count towards speed
                resumed = dest.with_name(dest.name + ".part").stat().st_size
            except OSError:
                resumed = 0

            def on_progress(
                done: int,
                tot: int,
                _task: DownloadTask = task,
                started: float = started,
                resumed: int = resumed,
            ) -> None:
                nonlocal last_emit
                now = time.perf_counter()
                if done < tot and now - last_emit < _PROGRESS_INTERVAL:
                    return
                last_emit = now
                elapsed = max(now - started, 1e-6)
                emit(DownloadProgress(_task, done, tot, max(done - resumed, 0) / elapsed))

            try:
                self._dl.download(
                    task.patch.url,
                    dest,
                    size=task.size,
                    sha1=sha1,
                    progress_cb=on_progress,
                    cancel=cancel,
                )
            except DownloadCancelledError:
                cancelled = True
                break
            except ChecksumMismatchError as exc:
                failed += 1
                emit(TaskFailed(task, str(exc), "verify"))
                continue
            except (DownloadError, OSError) as exc:
                failed += 1
                log.error("Download of %s failed: %s", task.code, exc)
                emit(TaskFailed(task, str(exc)))
                continue
            finished += 1
            emit(TaskFinished(task, dest, verified=verify))
            self.remove(task.code)

        result = QueueFinished(total, finished, skipped, failed, cancelled)
        emit(result)
        return result
