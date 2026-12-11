"""Look up available patches for title IDs or installed games."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

from ps3gud.domain.models import InstalledGame, Patch, TitleUpdates
from ps3gud.domain.versions import is_newer
from ps3gud.ports.errors import UpdateSourceError
from ps3gud.ports.protocols import TitleDB, UpdateSource

log = logging.getLogger(__name__)


class UnknownTitleIdError(ValueError):
    """The ID is not in the title database (legacy 'msg_titleIDNotValid')."""


def normalize_title_id(title_id: str) -> str:
    return title_id.strip().upper().replace("-", "")


def newer_patches(patches: Iterable[Patch], installed: str | None) -> list[Patch]:
    out: list[Patch] = []
    for patch in patches:
        try:
            if is_newer(patch.version, installed):
                out.append(patch)
        except ValueError:  # unparsable version string: don't hide it
            log.warning("Cannot compare versions %r / %r", patch.version, installed)
            out.append(patch)
    return out


class CheckUpdates:
    def __init__(self, source: UpdateSource, titledb: TitleDB, max_workers: int = 4) -> None:
        self._source = source
        self._db = titledb
        self._workers = max_workers

    def for_title_id(self, title_id: str, *, require_known: bool = True) -> TitleUpdates | None:
        """Manual lookup. Raises ``UnknownTitleIdError`` / ``UpdateSourceError``.

        Returns None if the server has no metadata for the title.
        """
        tid = normalize_title_id(title_id)
        name = self._db.get_name(tid)
        if name is None and require_known:
            raise UnknownTitleIdError(tid)
        result = self._source.fetch(tid)
        if result is None:
            return None
        result.title = name or result.title or tid
        return result

    def for_game(self, game: InstalledGame) -> TitleUpdates | None:
        """Updates newer than ``game.installed_version`` (None if the server has none)."""
        result = self._source.fetch(normalize_title_id(game.title_id))
        if result is None:
            return None
        result.title = self._db.get_name(game.title_id) or game.title or result.title
        result.patches = newer_patches(result.patches, game.installed_version)
        return result

    def for_games(
        self,
        games: Iterable[InstalledGame],
        progress_cb: Callable[[int, int, InstalledGame], None] | None = None,
        cancel: threading.Event | None = None,
        only_with_updates: bool = True,
    ) -> list[TitleUpdates]:
        """Check many games concurrently; results keep input order.

        Games whose lookup fails are logged and skipped.
        """
        games = list(games)
        total = len(games)
        done = 0
        lock = threading.Lock()

        def work(game: InstalledGame) -> TitleUpdates | None:
            nonlocal done
            if cancel is not None and cancel.is_set():
                return None
            try:
                return self.for_game(game)
            except UpdateSourceError as exc:
                log.warning("Update check failed for %s: %s", game.title_id, exc)
                return None
            finally:
                with lock:
                    done += 1
                    n = done
                if progress_cb:
                    progress_cb(n, total, game)

        with ThreadPoolExecutor(max_workers=self._workers) as pool:
            results = list(pool.map(work, games))
        return [r for r in results if r is not None and (r.patches or not only_with_updates)]
