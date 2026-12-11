"""Scan a PS3 (through ``ConsoleFS``) for installed games and their versions."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass

from ps3gud.domain.filenames import title_id_from_name
from ps3gud.domain.iso9660 import read_param_sfo
from ps3gud.domain.models import FsEntry, InstalledGame, ScanProgress
from ps3gud.domain.sfo import SfoError, SfoInfo, sfo_info
from ps3gud.domain.versions import is_newer
from ps3gud.ports.errors import ConsoleConnectionError, ConsoleFSError, ConsolePathNotFoundError
from ps3gud.ports.protocols import ConsoleFS

_ID_IN_NAME_RE = re.compile(r"\s*[\[(]?\b[BN][A-Z]{3}[-_ ]?[0-9]{5}\b[\])]?\s*", re.IGNORECASE)
log = logging.getLogger(__name__)

HDD_GAME_DIR = "/dev_hdd0/game"
DISC_SFO = "/dev_bdvd/PS3_GAME/PARAM.SFO"
GAMES_FOLDERS = ["/dev_hdd0/GAMES"] + [f"/dev_usb{i:03d}/GAMES" for i in range(8)]
ISO_FOLDERS = ["/dev_hdd0/PS3ISO"] + [f"/dev_usb{i:03d}/PS3ISO" for i in range(8)]
# Only retail-style IDs (4 letters + 5 digits) are considered; homebrew is skipped.
_TITLE_ID_RE = re.compile(r"^[A-Z]{4}[0-9]{5}$")

ScanCb = Callable[[ScanProgress], None]


def _version(info: SfoInfo) -> str | None:
    # SFO VERSION is the disc/package revision, not the app version: ignore it.
    return info.app_ver or None


@dataclass
class _Found:
    title_id: str
    title: str
    version: str | None
    source: str
    path: str
    is_patch: bool = False


def _newer(a: str | None, b: str | None) -> str | None:
    """Return the max of two optional versions."""
    if a is None:
        return b
    if b is None:
        return a
    try:
        return a if is_newer(a, b) else b
    except ValueError:
        return a


class ScanConsole:
    """``GameSource`` implementation over a ``ConsoleFS``."""

    def __init__(
        self,
        fs: ConsoleFS,
        progress_cb: ScanCb | None = None,
        cancel: threading.Event | None = None,
    ) -> None:
        self._fs = fs
        self._cb = progress_cb
        self._cancel = cancel or threading.Event()

    def _emit(self, msg: str, done: int = 0, total: int = 0) -> None:
        if self._cb:
            self._cb(ScanProgress(msg, done, total))

    def _list(self, path: str) -> list[FsEntry]:
        try:
            return self._fs.listdir(path)
        except ConsolePathNotFoundError:
            log.debug("Missing directory %s", path)
            return []
        except ConsoleConnectionError:
            raise
        except ConsoleFSError as exc:
            log.warning("Cannot list %s: %s", path, exc)
            return []

    def _read_sfo(self, path: str) -> SfoInfo | None:
        try:
            return sfo_info(self._fs.read_file(path))
        except ConsolePathNotFoundError:
            return None
        except ConsoleConnectionError:
            raise
        except (ConsoleFSError, SfoError) as exc:
            log.warning("Cannot read %s: %s", path, exc)
            return None

    def list_games(self) -> list[InstalledGame]:
        found: list[_Found] = []
        found += self._scan_hdd_game()
        found += self._scan_games_folders()
        found += self._scan_isos()
        found += self._scan_disc()
        return self._merge(found)

    @staticmethod
    def _valid_id(tid: str, where: str) -> bool:
        if _TITLE_ID_RE.match(tid):
            return True
        log.debug("Skipping %s: %r is not a retail title ID", where, tid)
        return False

    # ---- sources ----------------------------------------------------------------

    def _scan_hdd_game(self) -> list[_Found]:
        out: list[_Found] = []
        dirs = [e for e in self._list(HDD_GAME_DIR) if e.is_dir]
        for n, entry in enumerate(dirs, 1):
            if self._cancel.is_set():
                break
            path = f"{HDD_GAME_DIR}/{entry.name}"
            self._emit(path, n, len(dirs))
            info = self._read_sfo(f"{path}/PARAM.SFO")
            if info is None:
                continue
            tid = info.title_id.upper()
            if not self._valid_id(tid, path):
                continue
            cat = info.category.upper()
            if cat == "HG":
                out.append(_Found(tid, info.title, _version(info), "hdd", path))
            elif cat == "GD" and info.app_ver:
                out.append(_Found(tid, info.title, info.app_ver, "patch", path, is_patch=True))
            else:
                log.debug("Skipping %s (category %s, APP_VER %s)", path, cat, info.app_ver)
        return out

    def _scan_games_folders(self) -> list[_Found]:
        out: list[_Found] = []
        for root in GAMES_FOLDERS:
            dirs = [e for e in self._list(root) if e.is_dir]
            for n, entry in enumerate(dirs, 1):
                if self._cancel.is_set():
                    return out
                path = f"{root}/{entry.name}"
                self._emit(path, n, len(dirs))
                info = self._read_sfo(f"{path}/PS3_GAME/PARAM.SFO")
                if info is not None and info.title_id:
                    tid, title, version = info.title_id.upper(), info.title, _version(info)
                else:
                    tid = title_id_from_name(entry.name) or ""
                    title, version = entry.name, None
                if tid and self._valid_id(tid, path):
                    out.append(_Found(tid, title, version, "games_folder", path))
        return out

    def _scan_disc(self) -> list[_Found]:
        info = self._read_sfo(DISC_SFO)
        if info is None:
            return []
        tid = info.title_id.upper()
        if not self._valid_id(tid, DISC_SFO):
            return []
        return [_Found(tid, info.title, _version(info), "disc", "/dev_bdvd")]

    def _scan_isos(self) -> list[_Found]:
        out: list[_Found] = []
        for root in ISO_FOLDERS:
            isos = [
                e
                for e in self._list(root)
                if not e.is_dir and e.name.lower().endswith((".iso", ".iso.0"))
            ]
            for n, entry in enumerate(isos, 1):
                if self._cancel.is_set():
                    return out
                path = f"{root}/{entry.name}"
                self._emit(path, n, len(isos))
                found = self._inspect_iso(path, entry.name)
                if found is not None:
                    out.append(found)
        return out

    def _inspect_iso(self, path: str, name: str) -> _Found | None:
        def read(offset: int, length: int) -> bytes:
            return self._fs.read_range(path, offset, length)

        info: SfoInfo | None = None
        try:
            raw = read_param_sfo(read)
            if raw is not None:
                info = sfo_info(raw)
        except ConsoleConnectionError:
            raise
        except (ConsoleFSError, SfoError, ValueError, OSError) as exc:
            log.info("Could not read SFO from %s: %s", path, exc)
        if info is not None and _TITLE_ID_RE.match(info.title_id.upper()):
            return _Found(info.title_id.upper(), info.title, _version(info), "iso", path)
        tid = title_id_from_name(name)
        if tid is None or not _TITLE_ID_RE.match(tid):
            return None
        stem = name.rsplit(".", 1)[0] if name.lower().endswith(".iso") else name
        title = _ID_IN_NAME_RE.sub(" ", stem).strip(" -_") or tid
        return _Found(tid, title, None, "iso", path)

    # ---- merge ------------------------------------------------------------------

    @staticmethod
    def _merge(found: list[_Found]) -> list[InstalledGame]:
        """One entry per title ID; version = max(base, patches).

        Patches without any base game are kept with ``base_present=False``.
        """
        by_id: dict[str, list[_Found]] = {}
        for f in found:
            by_id.setdefault(f.title_id, []).append(f)
        games: list[InstalledGame] = []
        for tid, items in by_id.items():
            bases = [i for i in items if not i.is_patch]
            patches = [i for i in items if i.is_patch]
            version: str | None = None
            for i in items:
                version = _newer(version, i.version)
            if bases:
                primary = next((i for i in bases if i.source != "hdd"), bases[0])
                title = next((i.title for i in [primary, *bases, *patches] if i.title), tid)
                games.append(InstalledGame(tid, title, version, primary.source, primary.path))
            else:
                p = patches[0]
                title = next((i.title for i in patches if i.title), tid)
                games.append(
                    InstalledGame(tid, title, version, "patch_only", p.path, base_present=False)
                )
        games.sort(key=lambda g: (g.title.lower(), g.title_id))
        return games
