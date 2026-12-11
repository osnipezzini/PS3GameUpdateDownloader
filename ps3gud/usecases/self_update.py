"""Self-update: download the release archive, verify it, stage it, hand over to the helper.

Only a frozen (PyInstaller) build can replace itself; from source the UI just opens the
release page. The actual file replacement happens in ``ps3gud.updater_helper`` (a separate
process) because the running executable cannot overwrite itself on every platform.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ps3gud.ports.errors import DownloadCancelledError, DownloadError
from ps3gud.ports.protocols import Downloader, ProgressCb

log = logging.getLogger(__name__)

HELPER_BASENAME = "ps3gud-updater"
JOB_FILE = "update_job.json"


class SelfUpdateError(Exception):
    """Update could not be prepared (``args[0]`` is a short machine readable reason)."""


@dataclass(frozen=True)
class StagedUpdate:
    version: str
    root: Path  # directory holding the new files (archive content root)
    work_dir: Path  # directory to delete once installed


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def executable_suffix(platform: str | None = None) -> str:
    return ".exe" if (platform or sys.platform).startswith("win") else ""


def helper_name(platform: str | None = None) -> str:
    """File name of the updater helper on ``platform`` (default: the running one)."""
    return HELPER_BASENAME + executable_suffix(platform)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def safe_extract(archive: Path, dest: Path) -> None:
    """``extractall`` that refuses members escaping ``dest`` (zip-slip)."""
    base = dest.resolve()
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            target = (base / name).resolve()
            if target != base and base not in target.parents:
                raise SelfUpdateError(f"unsafe path in archive: {name}")
        zf.extractall(base)
        # zipfile drops the executable bit; restore it where the archive recorded one
        for info in zf.infolist():
            mode = info.external_attr >> 16
            if mode & 0o111 and not info.is_dir():
                (base / info.filename).chmod(mode & 0o777)


def content_root(extracted: Path) -> Path:
    """Legacy archives wrap everything in one folder: descend into it."""
    entries = list(extracted.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return extracted


class SelfUpdate:
    def __init__(
        self,
        downloader: Downloader,
        fetch_text: Callable[[str], str],
        work_root: Path | str,
        *,
        install_dir: Path | str | None = None,
        frozen: bool | None = None,
        spawn: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self._dl = downloader
        self._fetch_text = fetch_text
        self._work_root = Path(work_root)
        self.frozen = is_frozen() if frozen is None else frozen
        self.install_dir = (
            Path(install_dir) if install_dir else Path(sys.executable).resolve().parent
        )
        self._spawn = spawn

    @property
    def can_self_install(self) -> bool:
        return self.frozen

    # ---- download + verify + extract ---------------------------------------------------

    def prepare(
        self,
        check: Any,
        progress_cb: ProgressCb | None = None,
        cancel: threading.Event | None = None,
    ) -> StagedUpdate:
        """``check``: a ``ReleaseCheck`` with status ``new``.

        Raises ``SelfUpdateError`` or ``DownloadCancelledError``.
        """
        if not self.can_self_install:
            raise SelfUpdateError("not_frozen")
        if getattr(check, "status", None) != "new" or not check.download_url:
            raise SelfUpdateError("no_asset")
        work = self._work_root / "update"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        archive = work / os.path.basename(check.download_url)
        try:
            self._dl.download(
                check.download_url,
                archive,
                size=check.size,
                progress_cb=progress_cb,
                cancel=cancel,
            )
            expected = self._expected_hash(check)
            if expected is not None and sha256_of(archive) != expected:
                raise SelfUpdateError("checksum")
            if check.size is not None and archive.stat().st_size != int(check.size):
                raise SelfUpdateError("size")
            if not zipfile.is_zipfile(archive):
                raise SelfUpdateError("bad_archive")
            staging = work / "staging"
            staging.mkdir()
            safe_extract(archive, staging)
            archive.unlink()
            root = content_root(staging)
        except (DownloadCancelledError, SelfUpdateError):
            shutil.rmtree(work, ignore_errors=True)
            raise
        except (DownloadError, OSError, zipfile.BadZipFile) as exc:
            shutil.rmtree(work, ignore_errors=True)
            raise SelfUpdateError(f"download: {exc}") from exc
        return StagedUpdate(check.version, root, work)

    def _expected_hash(self, check: Any) -> str | None:
        """Hash from the ``.sha256`` companion file; None if the release has none."""
        if not check.sha256_url:
            return None
        try:
            text = self._fetch_text(check.sha256_url).strip()
        except Exception as exc:  # noqa: BLE001 - network adapter errors vary
            raise SelfUpdateError(f"checksum_fetch: {exc}") from exc
        return (text.split() or [""])[0].lower()

    # ---- hand over to the helper -----------------------------------------------------------

    def install(self, staged: StagedUpdate, *, pid: int | None = None) -> Path:
        """Spawn the helper; the caller must exit the application right afterwards."""
        helper_src = self.install_dir / helper_name()
        if not helper_src.is_file():
            raise SelfUpdateError("helper_missing")
        # run a copy from the work dir: the original lives in the directory being replaced
        helper = staged.work_dir / helper_src.name
        shutil.copy2(helper_src, helper)
        main_exe = self.install_dir / (Path(sys.executable).name)
        job = {
            "pid": os.getpid() if pid is None else pid,
            "install_dir": str(self.install_dir),
            "staging": str(staged.root),
            "work_dir": str(staged.work_dir),
            "relaunch": [str(main_exe)],
            "version": staged.version,
        }
        job_path = staged.work_dir / JOB_FILE
        job_path.write_text(json.dumps(job, indent=2), encoding="utf8")
        self._spawn([str(helper), str(job_path)], close_fds=True, cwd=str(staged.work_dir))
        log.info("Update helper started for %s", staged.version)
        return job_path
