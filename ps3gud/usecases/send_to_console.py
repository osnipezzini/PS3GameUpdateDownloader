"""Upload downloaded PKGs to the console and optionally trigger a webMAN install."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path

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
    InstallResponse,
    InstallStatus,
    UploadProgress,
    UploadResult,
)
from ps3gud.domain.sfo import SfoError, sfo_info
from ps3gud.domain.versions import parse_version
from ps3gud.ports.errors import ConsoleFSError, ConsolePathNotFoundError, UploadCancelledError
from ps3gud.ports.protocols import ConsoleFS, PackageInstaller

log = logging.getLogger(__name__)

DEFAULT_REMOTE_DIR = "/dev_hdd0/packages"
UploadCb = Callable[[UploadProgress | InstallStatus], None]
KeepWaitingCb = Callable[[Path], bool]  # "still installing?" -> True keeps waiting
_PKG_ID_VER = re.compile(r"_([A-Za-z]{4}\d{5})_(\d+(?:\.\d+)*)\.pkg$", re.IGNORECASE)
MAX_REMOTE_NAME = 128
_PKG_EXT = ".pkg"
_UNSAFE_RUN = re.compile(r"[^A-Za-z0-9._-]+")
_REPEATED_UNDERSCORE = re.compile(r"_{2,}")


def sanitize_pkg_name(name: str) -> str:
    """Make a file name safe for the PS3 filesystem.

    Keeps ``[A-Za-z0-9._-]``; every other run of characters becomes one ``_``.
    The ``.pkg`` extension is kept and the whole name is capped at
    ``MAX_REMOTE_NAME`` characters.
    """
    ext = ""
    stem = name
    if name.lower().endswith(_PKG_EXT):
        ext = name[-len(_PKG_EXT) :]
        stem = name[: -len(_PKG_EXT)]
    stem = _REPEATED_UNDERSCORE.sub("_", _UNSAFE_RUN.sub("_", stem))
    if not re.search(r"[A-Za-z0-9]", stem):
        stem = "package"  # covers empty names and "." / ".." (no path traversal)
    room = MAX_REMOTE_NAME - len(ext)
    return stem[:room] + ext


def parse_pkg_name(name: str) -> tuple[str | None, str | None]:
    """``<Title>_<TITLEID>_<VER>.pkg`` -> ``(TITLEID, VER)``; ``(None, None)`` otherwise."""
    m = _PKG_ID_VER.search(name)
    return (m.group(1).upper(), m.group(2)) if m else (None, None)


def _install_key(item: tuple[Path, str]) -> tuple:
    name = item[1].rsplit("/", 1)[-1]
    title_id, version = parse_pkg_name(name)
    if title_id is None:
        return (1, "", (), name)
    try:
        return (0, title_id, parse_version(version or ""), name)
    except ValueError:
        return (0, title_id, (), name)


def _version_reached(installed: str | None, wanted: str | None) -> bool:
    if installed is None or wanted is None:
        return False
    try:
        a, b = parse_version(installed), parse_version(wanted)
    except ValueError:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) >= b + (0,) * (width - len(b))


class SendToConsole:
    """Phase 1 uploads everything over FTP and closes it; phase 2 (optional) installs
    through webMAN one package at a time, never while FTP is transferring."""

    def __init__(
        self,
        fs: ConsoleFS,
        installer: PackageInstaller | None = None,
        remote_dir: str = DEFAULT_REMOTE_DIR,
        *,
        install_timeout: float = 1200.0,
        poll_interval: float = 10.0,
        verify_grace: float = 60.0,
        tick: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fs = fs
        self._installer = installer
        self._remote_dir = remote_dir.rstrip("/")
        self._limit = install_timeout
        self._poll = poll_interval
        self._grace = verify_grace
        self._tick = tick
        self._sleep = sleep
        self._clock = clock
        self._keep_waiting: KeepWaitingCb | None = None

    def remote_path_for(self, local: Path) -> str:
        return f"{self._remote_dir}/{sanitize_pkg_name(Path(local).name)}"

    # ---- phase 1: FTP ------------------------------------------------------------------

    def _installed_via_ftp(self, title_id: str) -> str | None:
        """APP_VER from the installed PARAM.SFO over FTP; HTTP fallback if FTP fails."""
        path = f"/dev_hdd0/game/{title_id}/PARAM.SFO"
        try:
            return sfo_info(self._fs.read_file(path)).app_ver
        except ConsolePathNotFoundError:
            return None  # not installed
        except (ConsoleFSError, SfoError, ValueError, OSError) as exc:
            log.debug("FTP read of %s failed (%s); trying HTTP", path, exc)
        return self._installer.installed_version(title_id) if self._installer else None

    def _upload_all(self, files, progress_cb, cancel, precheck) -> list[UploadResult]:  # noqa: ANN001
        results: list[UploadResult] = []
        try:
            self._fs.connect()
            self._fs.makedirs(self._remote_dir)
        except ConsoleFSError as exc:
            self._close_fs()
            return [UploadResult(p, self.remote_path_for(p), False, str(exc)) for p in files]
        seen: dict[str, str | None] = {}
        try:
            for index, local in enumerate(files, 1):
                remote = self.remote_path_for(local)
                if cancel is not None and cancel.is_set():
                    results.append(UploadResult(local, remote, False, not_started=True))
                    if progress_cb:
                        progress_cb(InstallStatus(local, INSTALL_NOT_STARTED))
                    continue
                if precheck:
                    title_id, version = parse_pkg_name(local.name)
                    if title_id is not None:
                        if title_id not in seen:
                            seen[title_id] = self._installed_via_ftp(title_id)
                        if _version_reached(seen[title_id], version):
                            r = UploadResult(local, remote, True, install_state=INSTALL_ALREADY)
                            r.installed_version = seen[title_id]
                            results.append(r)
                            if progress_cb:
                                progress_cb(
                                    InstallStatus(local, INSTALL_ALREADY, version=seen[title_id])
                                )
                            continue
                try:
                    total = local.stat().st_size
                    if self._fs.size(remote) == total:
                        r = UploadResult(local, remote, True, upload_skipped=True)
                        results.append(r)
                        if progress_cb:
                            progress_cb(InstallStatus(local, UPLOAD_ON_CONSOLE))
                        continue

                    def cb(done: int, tot: int, _l=local, _r=remote, _i=index) -> None:  # noqa: ANN001
                        if progress_cb:
                            progress_cb(UploadProgress(_l, _r, done, tot, _i, len(files)))

                    self._fs.upload(local, remote, cb, resume=True, cancel=cancel)
                    remote_size = self._fs.size(remote)
                    if remote_size != total:
                        results.append(
                            UploadResult(
                                local,
                                remote,
                                False,
                                f"size mismatch: remote {remote_size}, local {total}",
                            )
                        )
                        continue
                    results.append(UploadResult(local, remote, True))
                    if progress_cb:
                        progress_cb(InstallStatus(local, UPLOAD_UPLOADED))
                except UploadCancelledError:
                    results.append(UploadResult(local, remote, False, not_started=True))
                    if progress_cb:
                        progress_cb(InstallStatus(local, INSTALL_NOT_STARTED))
                except (ConsoleFSError, OSError) as exc:
                    log.error("Upload of %s failed: %s", local, exc)
                    results.append(UploadResult(local, remote, False, str(exc)))
        finally:
            self._close_fs()
        return results

    def _close_fs(self) -> None:
        try:
            self._fs.close()
        except Exception:  # noqa: BLE001 - closing must never mask the result
            log.debug("closing FTP failed", exc_info=True)

    # ---- public --------------------------------------------------------------------------

    def send(
        self,
        paths: Iterable[Path],
        progress_cb: UploadCb | None = None,
        cancel: threading.Event | None = None,
        install: bool = False,
        delete_after: bool = False,
        keep_waiting: KeepWaitingCb | None = None,
    ) -> list[UploadResult]:
        """Upload, then optionally install.

        With ``install`` every pkg whose version is <= the installed APP_VER is skipped
        before uploading. ``keep_waiting(path)`` is asked when an install outlasts the
        limit; without it the queue stops there (remaining items become "not started").
        """
        files = [Path(p) for p in paths]
        do_install = install and self._installer is not None
        self._keep_waiting = keep_waiting
        results = self._upload_all(files, progress_cb, cancel, do_install)  # FTP closed after
        if do_install:
            self._install_all(results, progress_cb, cancel, keep=not delete_after)
        return results

    # ---- phase 2: webMAN -----------------------------------------------------------------

    def _install_all(self, results, progress_cb, cancel, keep: bool) -> None:  # noqa: ANN001
        def emit(r: UploadResult, state: str, **kw) -> None:  # noqa: ANN003
            r.install_state = state
            r.install_error = kw.get("error")
            if progress_cb:
                progress_cb(InstallStatus(r.local_path, state, **kw))

        pending = sorted(
            (r for r in results if r.ok and r.install_state != INSTALL_ALREADY),
            key=lambda r: _install_key((r.local_path, r.remote_path)),
        )
        for r in pending:
            emit(r, INSTALL_WAITING)
        stop_reason: str | None = None
        for r in pending:
            if stop_reason is not None:
                emit(r, INSTALL_NOT_STARTED, error=stop_reason)
                continue
            if cancel is not None and cancel.is_set():
                stop_reason = "cancelled"
                emit(r, INSTALL_NOT_STARTED, error=stop_reason)
                continue
            if not self._installer.detect():
                stop_reason = "webMAN is not responding"
                emit(r, INSTALL_FAILED, error=stop_reason)
                continue
            state = self._install_one(r, progress_cb, emit, keep)
            if state == INSTALL_NOT_CONFIRMED:
                stop_reason = "stopped while waiting for the previous install"

    def _install_one(self, r: UploadResult, progress_cb, emit, keep: bool) -> str:  # noqa: ANN001
        title_id, version = parse_pkg_name(r.remote_path.rsplit("/", 1)[-1])
        start = self._clock()
        current = self._installer.installed_version(title_id) if title_id else None
        if _version_reached(current, version):  # finished late or installed by hand
            r.installed, r.installed_version = True, current
            emit(r, INSTALL_INSTALLED, version=current)
            return INSTALL_INSTALLED
        emit(r, INSTALL_INSTALLING, elapsed=0.0)

        box: list[InstallResponse] = []
        done = threading.Event()

        def call() -> None:
            try:
                box.append(self._installer.install(r.remote_path, keep=keep))
            except Exception as exc:  # noqa: BLE001
                box.append(InstallResponse("failed", str(exc)))
            finally:
                done.set()

        threading.Thread(target=call, daemon=True, name="webman-install").start()
        while not done.wait(self._tick):
            emit(r, INSTALL_INSTALLING, elapsed=self._clock() - start)
        resp = box[0]

        if resp.status == "failed":
            emit(r, INSTALL_FAILED, error=resp.error)
            return INSTALL_FAILED
        if resp.status == "ok" and title_id is None:
            r.installed = True
            emit(r, INSTALL_INSTALLED)  # cannot verify without a title id
            return INSTALL_INSTALLED

        # "ok" -> short grace period to let the SFO appear; "timeout" -> full limit
        limit = self._grace if resp.status == "ok" else self._limit
        while True:
            found = self._verify(r, title_id, version, start, limit, emit)
            if found is not None:
                r.installed, r.installed_version = True, found
                emit(r, INSTALL_INSTALLED, version=found)
                return INSTALL_INSTALLED
            # A slow install is not a failure: ask whether to keep waiting.
            if self._keep_waiting is None or not self._keep_waiting(r.local_path):
                break
            limit = self._limit
        emit(r, INSTALL_NOT_CONFIRMED, elapsed=self._clock() - start)
        return INSTALL_NOT_CONFIRMED

    def _verify(self, r, title_id, version, start, limit, emit) -> str | None:  # noqa: ANN001
        """Poll PARAM.SFO over HTTP until APP_VER >= pkg version or ``limit`` elapses."""
        if title_id is None or version is None:
            return None
        deadline = self._clock() + limit
        while True:
            found = self._installer.installed_version(title_id)
            if _version_reached(found, version):
                return found
            if self._clock() >= deadline:
                return None
            self._sleep(self._poll)
            emit(r, INSTALL_INSTALLING, elapsed=self._clock() - start)
