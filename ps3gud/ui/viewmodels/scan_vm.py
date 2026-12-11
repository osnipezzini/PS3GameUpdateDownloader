"""Console scan view model: list installed games and the patches they lack."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import Signal

from ps3gud.domain.models import InstalledGame, Patch, ScanProgress, TitleUpdates
from ps3gud.domain.versions import is_newer
from ps3gud.ui.viewmodels.base import BaseViewModel, Translate
from ps3gud.ui.workers import BackgroundTask

STATUS_UPDATE, STATUS_OK, STATUS_UNKNOWN = "update", "ok", "unknown"


@dataclass
class ScanRow:
    game: InstalledGame
    updates: TitleUpdates | None = None
    status: str = STATUS_UNKNOWN
    patches: list[Patch] = field(default_factory=list)

    @property
    def latest(self) -> str | None:
        best: str | None = None
        for p in self.patches:
            try:
                if best is None or is_newer(p.version, best):
                    best = p.version
            except ValueError:
                best = best or p.version
        return best or (self.game.installed_version if self.status == STATUS_OK else None)


@dataclass(frozen=True)
class CheckProgress:
    done: int
    total: int


def build_rows(games: list[InstalledGame], results: list[TitleUpdates]) -> list[ScanRow]:
    by_id = {r.title_id.upper(): r for r in results}
    rows: list[ScanRow] = []
    for g in games:
        r = by_id.get(g.title_id.upper())
        if r is None:
            rows.append(ScanRow(g))
        elif r.patches:
            rows.append(ScanRow(g, r, STATUS_UPDATE, list(r.patches)))
        else:
            rows.append(ScanRow(g, r, STATUS_OK))
    return rows


class ScanViewModel(BaseViewModel):
    rowsChanged = Signal()
    progress = Signal(str, object, object)  # text, done, total
    scanFinished = Signal(int, int)  # games, with updates

    def __init__(
        self,
        scanner_factory: Callable[[dict[str, Any], Callable, threading.Event], Any],
        check_updates: Any,
        add_to_queue: Callable[[Patch, str], bool],
        config: dict[str, Any],
        save_config: Callable[[dict[str, Any]], None] | None = None,
        *,
        tr: Translate | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(tr, parent)
        self._factory = scanner_factory
        self._check = check_updates
        self._add = add_to_queue
        self.config = config
        self._save = save_config
        self._task = BackgroundTask(self)
        self._task.progress.connect(self._on_progress)
        self._task.finished.connect(self._on_done)
        self._task.failed.connect(self._on_failed)
        self._task.runningChanged.connect(self.busyChanged)
        self.rows: list[ScanRow] = []
        self.show_orphans = False
        self._conn: dict[str, Any] = {}

    @property
    def busy(self) -> bool:
        return self._task.running

    @property
    def visible_rows(self) -> list[ScanRow]:
        """Rows shown in the table; patches without a detected game are opt-in."""
        if self.show_orphans:
            return list(self.rows)
        return [r for r in self.rows if r.game.base_present]

    def set_show_orphans(self, show: bool) -> None:
        if show != self.show_orphans:
            self.show_orphans = show
            self.rowsChanged.emit()

    def connection_defaults(self) -> dict[str, Any]:
        c = self.config
        return {
            "console_host": c.get("console_host", ""),
            "console_port": int(c.get("console_port", 21) or 21),
            "console_user": c.get("console_user", "anonymous"),
            "console_pass": c.get("console_pass", ""),
        }

    def scan(self, host: str, port: int, user: str, password: str) -> bool:
        if self.busy:
            return False
        if not host.strip():
            self.fail(self.t("window_scan_nohost"))
            return False
        conn = {
            "console_host": host.strip(),
            "console_port": int(port),
            "console_user": user or "anonymous",
            "console_pass": password,
        }
        self.rows = []
        self.rowsChanged.emit()

        def work(emit, cancel: threading.Event):  # noqa: ANN001, ANN202
            scanner = self._factory(conn, emit, cancel)
            games = scanner.list_games()
            if cancel.is_set():
                return games, []
            results = self._check.for_games(
                games,
                lambda n, total, _g: emit(CheckProgress(n, total)),
                cancel,
                only_with_updates=False,
            )
            return games, results

        self._conn = conn
        return self._task.start(work)

    def cancel(self) -> None:
        self._task.cancel()

    def _on_progress(self, ev: Any) -> None:
        if isinstance(ev, ScanProgress):
            self.progress.emit(self.t("window_scan_scanning", ev.message), ev.done, ev.total)
        elif isinstance(ev, CheckProgress):
            self.progress.emit(
                self.t("window_scan_checking", ev.done, ev.total), ev.done, ev.total
            )

    def _on_done(self, result: tuple[list[InstalledGame], list[TitleUpdates]]) -> None:
        games, results = result
        self.rows = build_rows(games, results)
        if self._save:  # remember the connection parameters (secret handling is up to the store)
            self._save(dict(self._conn))
        vis = self.visible_rows
        n_upd = sum(1 for r in vis if r.status == STATUS_UPDATE)
        self.say(self.t("window_scan_done", len(vis), n_upd))
        self.rowsChanged.emit()
        self.scanFinished.emit(len(vis), n_upd)

    def _on_failed(self, exc: BaseException) -> None:
        self.fail(self.t("window_scan_failed", exc))
        self.rowsChanged.emit()

    def missing_patches(self) -> list[tuple[Patch, str]]:
        return [(p, r.game.title) for r in self.visible_rows for p in r.patches]

    def add_missing_to_queue(self) -> int:
        added = sum(1 for p, title in self.missing_patches() if self._add(p, title))
        self.say(self.t("window_scan_added", added))
        return added

    def wait(self) -> None:
        self._task.cancel()
        self._task.wait(3000)
