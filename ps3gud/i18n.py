"""Localisation loader for ``loc/*.json`` (format unchanged from the legacy app)."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def default_loc_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    return base / "loc"


class Loc:
    def __init__(self, loc_dir: Path | str | None = None, language: str = "en") -> None:
        self.loc_dir = Path(loc_dir) if loc_dir else default_loc_dir()
        self._files: dict[str, Path] = {}
        self._languages: list[dict[str, str]] = []
        self._fallback: dict[str, Any] = {}
        self._current: dict[str, Any] = {}
        self._code = "en"
        self._scan()
        self._fallback = self._load("en")
        self._current = self._fallback
        self.set_language(language)

    def _scan(self) -> None:
        for f in sorted(self.loc_dir.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf8"))
                short = data["language_short"]["string"]
                name = data["language_name"]["string"]
            except (OSError, ValueError, KeyError) as exc:
                log.warning("Skipping invalid loc file %s: %s", f, exc)
                continue
            self._files[short] = f
            self._languages.append({"language_name": name, "language_short": short})

    def _load(self, code: str) -> dict[str, Any]:
        path = self._files.get(code)
        if path is None:
            return {}
        return json.loads(path.read_text(encoding="utf8"))

    @property
    def languages(self) -> list[dict[str, str]]:
        return list(self._languages)

    @property
    def language(self) -> str:
        return self._code

    def set_language(self, code: str) -> bool:
        if code not in self._files:
            log.warning("Unknown language %r, keeping %r", code, self._code)
            return False
        self._current = self._load(code)
        self._code = code
        return True

    def get(self, key: str, args: Sequence[Any] = ()) -> str:
        for table in (self._current, self._fallback):
            try:
                return str(table[key]["string"]).format(*args)
            except KeyError:
                continue
            except (IndexError, ValueError):
                log.warning("Bad format arguments for loc key %r", key)
                return str(table[key]["string"])
        return f'ERROR "{key}"'

    __call__ = get
