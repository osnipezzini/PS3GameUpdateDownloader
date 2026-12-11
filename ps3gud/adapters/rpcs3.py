"""GameSource reading RPCS3's ``games.yml`` (``TITLEID: path`` mapping)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

import yaml

from ps3gud.domain.models import InstalledGame
from ps3gud.domain.sfo import SfoError, sfo_info
from ps3gud.domain.versions import is_newer

log = logging.getLogger(__name__)


def _version_of(info) -> str | None:  # noqa: ANN001
    return info.app_ver or info.version


class Rpcs3GameSource:
    def __init__(
        self,
        games_yml: Path | str,
        name_lookup: Callable[[str], str | None] | None = None,
    ) -> None:
        self.games_yml = Path(games_yml)
        self._name = name_lookup or (lambda _id: None)

    def list_games(self) -> list[InstalledGame]:
        try:
            with open(self.games_yml, encoding="utf8") as f:
                data = yaml.safe_load(f)
        except (OSError, yaml.YAMLError) as exc:
            log.error("Cannot read %s: %s", self.games_yml, exc)
            return []
        if not isinstance(data, dict):
            return []
        games: list[InstalledGame] = []
        for raw_id, raw_path in data.items():
            title_id = str(raw_id).upper().replace("-", "")
            path = str(raw_path or "")
            title, version = self._inspect(title_id, path)
            games.append(
                InstalledGame(
                    title_id=title_id,
                    title=title or self._name(title_id) or title_id,
                    installed_version=version,
                    source="rpcs3",
                    path=path,
                )
            )
        return games

    def _inspect(self, title_id: str, path: str) -> tuple[str, str | None]:
        title = ""
        version: str | None = None
        root = Path(path) if path else None
        candidates: list[Path] = []
        if root is not None:
            candidates += [root / "PARAM.SFO", root / "PS3_GAME" / "PARAM.SFO"]
        # installed patches live in <rpcs3 dir>/dev_hdd0/game/<ID>
        candidates.append(self.games_yml.parent / "dev_hdd0" / "game" / title_id / "PARAM.SFO")
        for sfo_path in candidates:
            try:
                info = sfo_info(sfo_path.read_bytes())
            except (OSError, SfoError):
                continue
            title = title or info.title
            v = _version_of(info)
            if v is not None:
                try:
                    if version is None or is_newer(v, version):
                        version = v
                except ValueError:
                    version = version or v
        return title, version
