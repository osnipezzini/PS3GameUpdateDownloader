"""TitleDB backed by the project's ``titledb.json`` (with remote refresh)."""

from __future__ import annotations

import json
import logging
import os
import shutil
import unicodedata
from collections.abc import Callable, Mapping
from pathlib import Path

import requests

log = logging.getLogger(__name__)

RANK_EXACT, RANK_PREFIX, RANK_CONTAINS = 0, 1, 2


def fold_text(text: str) -> str:
    """Case- and accent-insensitive form of ``text`` used for matching."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.casefold()


REMOTE_BASE = "https://raw.githubusercontent.com/shinrax2/PS3GameUpdateDownloader/master/"
REMOTE_DB = REMOTE_BASE + "titledb.json"
REMOTE_META = REMOTE_BASE + "release.json"


class JsonTitleDB:
    """``path`` is the user copy; ``bundled`` (optional) seeds it on first run."""

    def __init__(
        self,
        path: Path | str,
        bundled: Path | str | None = None,
        *,
        proxies: Callable[[], Mapping[str, str]] | None = None,
        auto_update: Callable[[], bool] | bool = True,
        timeout: float = 30.0,
    ) -> None:
        self.path = Path(path)
        self._bundled = Path(bundled) if bundled else None
        self._proxies = proxies or (lambda: {})
        self._auto = auto_update if callable(auto_update) else (lambda: auto_update)
        self._timeout = timeout
        self.version = 0
        self._names: dict[str, str] = {}
        self._entries: list[tuple[str, str]] = []
        self._index: list[tuple[str, str, str]] = []  # (id, name, folded name)
        self._seed()
        self.load()

    def _seed(self) -> None:
        if self.path.exists() or not self._bundled or not self._bundled.exists():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self._bundled, self.path)

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf8"))
        except (OSError, ValueError) as exc:
            log.error("Could not load titledb %s: %s", self.path, exc)
            return
        self._entries = [(i["id"], i["name"]) for i in data["db"]]
        self._names = dict(self._entries)
        self._index = [(i, n, fold_text(n)) for i, n in self._entries]
        self.version = int(data.get("version", 0))
        log.info("Loaded titledb %s (v%s, %d titles)", self.path, self.version, len(self._entries))

    def get_name(self, title_id: str) -> str | None:
        return self._names.get(title_id.strip().upper().replace("-", ""))

    def contains(self, title_id: str) -> bool:
        return self.get_name(title_id) is not None

    def search(self, query: str, limit: int = 50) -> list[tuple[str, str]]:
        """Titles matching ``query``, best first.

        Matching ignores case and accents. Ranking: exact name or title ID,
        then name prefix, then substring (in the name or the ID). Ties are
        ordered by name.
        """
        q = fold_text(query.strip())
        if not q:
            return []
        ranked: list[tuple[int, str, str, str]] = []
        for tid, name, folded in self._index:
            tid_l = tid.lower()
            if folded == q or tid_l == q:
                rank = RANK_EXACT
            elif folded.startswith(q):
                rank = RANK_PREFIX
            elif q in folded or q in tid_l:
                rank = RANK_CONTAINS
            else:
                continue
            ranked.append((rank, folded, tid, name))
        ranked.sort(key=lambda r: (r[0], r[1]))
        return [(tid, name) for _rank, _folded, tid, name in ranked[:limit]]

    def refresh(self) -> bool:
        """Download a newer titledb if the remote ``tdb_version`` is higher."""
        if not self._auto():
            return False
        proxies = dict(self._proxies())
        try:
            meta = requests.get(REMOTE_META, proxies=proxies, timeout=self._timeout).json()
            if self.version >= int(meta["tdb_version"]):
                return False
            log.info("New titledb version available")
            new = requests.get(REMOTE_DB, proxies=proxies, timeout=self._timeout).json()
        except (requests.exceptions.RequestException, ValueError, KeyError) as exc:
            log.warning("Titledb refresh failed: %s", exc)
            return False
        bak = self.path.with_name(self.path.name + ".bak")
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(new, ensure_ascii=False), encoding="utf8")
        if self.path.exists():
            if bak.exists():
                bak.unlink()
            os.replace(self.path, bak)
        os.replace(tmp, self.path)
        self.load()
        return True
