"""Search / check-for-updates view model."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, Signal

from ps3gud.domain.filenames import parse_title_id
from ps3gud.domain.models import InstalledGame, Patch, TitleUpdates
from ps3gud.ports.errors import UpdateSourceError
from ps3gud.ui.viewmodels.base import BaseViewModel, Translate
from ps3gud.ui.workers import BackgroundTask
from ps3gud.usecases.check_updates import CheckUpdates, UnknownTitleIdError

QueueAdd = Callable[[Patch, str], bool]

SUGGEST_DEBOUNCE_MS = 250
SUGGEST_LIMIT = 50  # max titles shown in the dropdown / checked by one name search
CHECK_WORKERS = 4


class MainViewModel(BaseViewModel):
    resultsChanged = Signal()
    releaseFound = Signal(object, str)  # ReleaseCheck, current version
    patchesQueued = Signal(int)
    suggestionsChanged = Signal(list)  # [(title_id, name)] for the search dropdown

    def __init__(
        self,
        check_updates: CheckUpdates,
        add_to_queue: QueueAdd,
        config: dict[str, Any],
        *,
        tr: Translate | None = None,
        rpcs3_source_factory: Callable[[Path], Any] | None = None,
        release_checker: Any | None = None,
        titledb: Any | None = None,
        parent=None,  # noqa: ANN001
    ) -> None:
        super().__init__(tr, parent)
        self._check = check_updates
        self._add = add_to_queue
        self._config = config
        self._rpcs3_factory = rpcs3_source_factory
        self._release = release_checker
        self._titledb = titledb
        self._search = BackgroundTask(self)
        self._suggest_timer = QTimer(self)
        self._suggest_timer.setSingleShot(True)
        self._suggest_timer.setInterval(SUGGEST_DEBOUNCE_MS)
        self._suggest_timer.timeout.connect(self._emit_suggestions)
        self._import = BackgroundTask(self)
        self._misc = BackgroundTask(self)
        self._release_task = BackgroundTask(self)
        self.results: list[TitleUpdates] = []  # one per checked title ID
        self.query = ""  # text of the last search
        self.typed_query = ""  # text currently in the search box
        self._search.finished.connect(self._on_search_done)
        self._search.failed.connect(self._on_search_failed)
        self._search.runningChanged.connect(self._busy_changed)
        self._import.finished.connect(self._on_import_done)
        self._import.failed.connect(lambda e: self.fail(str(e)))
        self._import.progress.connect(self._on_import_progress)
        self._import.runningChanged.connect(self._busy_changed)
        self._release_task.finished.connect(self._on_release_done)
        self._release_task.failed.connect(lambda e: self.log.warning("release check: %s", e))
        self._misc.finished.connect(self._on_titledb_done)

    # ---- state ------------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self._search.running or self._import.running

    def _busy_changed(self, _running: bool) -> None:
        self.busyChanged.emit(self.busy)

    @property
    def result(self) -> TitleUpdates | None:
        return self.results[0] if self.results else None

    @property
    def patches(self) -> list[Patch]:
        return [p for r in self.results for p in r.patches]

    @property
    def title(self) -> str:
        return self.result.title if self.result else ""

    @property
    def title_id(self) -> str:
        return ", ".join(r.title_id for r in self.results)

    # ---- search -------------------------------------------------------------------

    def query_changed(self, text: str) -> None:
        """Search box edited: refresh the dropdown after a short pause."""
        self.typed_query = text.strip()
        if not self.typed_query or parse_title_id(self.typed_query):
            self._suggest_timer.stop()
            self.suggestionsChanged.emit([])
            return
        self._suggest_timer.start()  # restarts the debounce on every keystroke

    def _emit_suggestions(self) -> None:
        pairs = self._titledb.search(self.typed_query, SUGGEST_LIMIT) if self._titledb else []
        self.suggestionsChanged.emit(list(pairs))

    def search(self, text: str) -> bool:
        """Check updates for a title ID, or for every title matching a name."""
        text = text.strip()
        if not text or self.busy:
            return False
        self.query = text
        self.say(f"{text} ...")
        tid = parse_title_id(text)
        if tid is not None:
            return self._search.start(lambda _e, _c: [self._check.for_title_id(tid)])
        ids = self._match_ids(text)
        if not ids:
            self._clear_results()
            self.fail(self.t("window_main_search_no_match", text))
            return False
        return self._search.start(lambda _e, _c: self._check_many(ids))

    def _match_ids(self, text: str) -> list[str]:
        if self._titledb is None:
            return []
        ids: list[str] = []
        for tid, _name in self._titledb.search(text, SUGGEST_LIMIT):
            if tid not in ids:
                ids.append(tid)
        return ids

    def _check_many(self, ids: list[str]) -> list[TitleUpdates | None]:
        """Check several title IDs concurrently; unreachable ones give None."""

        def one(tid: str) -> TitleUpdates | None:
            try:
                return self._check.for_title_id(tid)
            except UpdateSourceError as exc:
                self.log.warning("update check failed for %s: %s", tid, exc)
                return None

        with ThreadPoolExecutor(max_workers=CHECK_WORKERS) as pool:
            return list(pool.map(one, ids))

    def _clear_results(self) -> None:
        self.results = []
        self.resultsChanged.emit()

    def _on_search_done(self, results: list[TitleUpdates | None]) -> None:
        found = [r for r in results if r is not None]
        self.results = found
        if not found:
            self.fail(self.t("msg_metaNotAvailable"))
        elif not self.patches:
            self.fail(self.t("msg_metaFileEmpty"))
        else:
            if len(found) == 1:
                self.say(self.t("msg_titleIDIs", found[0].title, found[0].title_id))
            else:
                self.say(self.t("window_main_search_found", len(found), len(self.patches)))
            if self._config.get("add_all_updates_to_queue_automatically"):
                for r in found:
                    self.queue_patches(r.patches, r.title)
        self.resultsChanged.emit()

    def _on_search_failed(self, exc: BaseException) -> None:
        self.results = []
        if isinstance(exc, UnknownTitleIdError):
            self.fail(self.t("msg_titleIDNotValid"))
        elif isinstance(exc, UpdateSourceError):
            key = "msg_metaFileBrokenSyntax" if exc.kind == "parse" else "msg_metaNotAvailable"
            self.fail(f"{self.t(key, self.query)} {exc}")
            if exc.kind == "network":
                self.say(self.t("msg_checkProxySettings"))
        else:
            self.fail(f"{type(exc).__name__}: {exc}", fatal=True)
        self.resultsChanged.emit()

    # ---- queue helpers ------------------------------------------------------------

    def queue_patches(self, patches: list[Patch], title: str | None = None) -> int:
        names = {r.title_id: r.title for r in self.results}
        added = sum(1 for p in patches if self._add(p, title or names.get(p.title_id, self.title)))
        if added:
            self.say(f"+{added}")
        self.patchesQueued.emit(added)
        return added

    # ---- RPCS3 import ---------------------------------------------------------------

    def import_rpcs3(self, games_yml: str) -> bool:
        if self.busy or not self._rpcs3_factory:
            return False
        path = Path(games_yml)
        if not path.is_file():
            self.fail(f"{games_yml}: not found")
            return False
        factory = self._rpcs3_factory

        def work(emit, cancel: threading.Event):  # noqa: ANN001, ANN202
            games: list[InstalledGame] = factory(path).list_games()
            return self._check.for_games(
                games, lambda n, total, g: emit((n, total, g.title)), cancel
            )

        self._config["rpcs3_games_yml"] = str(path)
        return self._import.start(work)

    def cancel_import(self) -> None:
        self._import.cancel()

    def _on_import_progress(self, ev: Any) -> None:
        n, total, title = ev
        self.message.emit(f"RPCS3 {n}/{total}: {title}")

    def _on_import_done(self, results: list[TitleUpdates]) -> None:
        count = 0
        for r in results:
            count += sum(1 for p in r.patches if self._add(p, r.title))
        self.say(f"RPCS3: {len(results)} games with updates, {count} patches queued")
        self.patchesQueued.emit(count)

    # ---- startup checks ---------------------------------------------------------------

    def check_release(self) -> None:
        if self._release is None or not self._config.get("checkForNewRelease", True):
            return
        self._release_task.start(lambda _e, _c: self._release.check())

    def _on_release_done(self, check: Any) -> None:
        if check.status == "new":
            self.say(self.t("msg_foundNewRelease", check.version))
            self.releaseFound.emit(check, self._release.version)
        elif check.status == "up_to_date":
            self.say(self.t("msg_alreadyUpToDate"))
        elif check.status == "unreachable":
            self.say(self.t("msg_relCheckError"))
        else:
            self.say(self.t("msg_NoReleaseArchiveForPlatformOrArch", "-", "-", "-"))

    def refresh_titledb(self) -> None:
        if self._titledb is None or not self._config.get("update_titledb", True):
            return
        self._misc.start(lambda _e, _c: self._titledb.refresh())

    def _on_titledb_done(self, changed: bool) -> None:
        if changed:
            self.say(self.t("msg_newTitleDbVersion"))

    def wait(self) -> None:
        self._suggest_timer.stop()
        for task in (self._search, self._import, self._misc, self._release_task):
            task.cancel()
            task.wait(3000)
