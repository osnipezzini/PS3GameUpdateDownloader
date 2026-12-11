"""Standalone update helper (built as ``ps3gud-updater``). No Qt.

Usage: ``ps3gud-updater <job.json>``. Waits for the main app (PID) to exit, copies the
staged files over the install directory, relaunches the app and removes the work dir.
User data (config lives in the per-user config dir; ``config.json`` / ``downloadedPKGs``
next to the executable) is never deleted: files are only overwritten, not wiped.
"""

from __future__ import annotations

import functools
import json
import logging
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PRESERVE = {"config.json", "downloadedPKGs"}
log = logging.getLogger("ps3gud.updater")


def wait_for_exit(pid: int | None, timeout: float = 60.0, interval: float = 0.1) -> bool:
    """Block until process ``pid`` is gone. Returns False on timeout."""
    if pid is None:
        return True
    import psutil

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not psutil.pid_exists(pid):
            return True
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(interval)
    return False


def _retry(fn, *args, attempts: int = 50, delay: float = 0.2):  # noqa: ANN001, ANN202
    for i in range(attempts):
        try:
            return fn(*args)
        except OSError:
            if i == attempts - 1:
                raise
            time.sleep(delay)  # file still locked (Windows) -> wait


def replace_install(staging: Path, install_dir: Path) -> None:
    """Overlay ``staging`` onto ``install_dir`` (stale bundled libs dir is replaced wholesale)."""
    for entry in staging.iterdir():
        if entry.name in PRESERVE:
            continue
        target = install_dir / entry.name
        if entry.is_dir():
            if entry.name.startswith("_internal") and target.exists():
                _retry(shutil.rmtree, target)
            _retry(functools.partial(shutil.copytree, entry, target, dirs_exist_ok=True))
        else:
            if target.exists() or target.is_symlink():
                _retry(target.unlink)
            _retry(shutil.copy2, entry, target)


def run(job_path: Path) -> int:
    job = json.loads(Path(job_path).read_text(encoding="utf8"))
    work = Path(job["work_dir"])
    log.info("waiting for pid %s", job.get("pid"))
    if not wait_for_exit(job.get("pid")):
        log.error("main application did not exit; aborting")
        return 2
    try:
        replace_install(Path(job["staging"]), Path(job["install_dir"]))
    except OSError:
        log.exception("install failed")
        return 3
    log.info("installed %s; relaunching", job.get("version"))
    subprocess.Popen(job["relaunch"], cwd=job["install_dir"], close_fds=True)
    # the helper runs from inside work_dir: its own file may be locked on Windows, so ignore errors
    time.sleep(0.5)
    shutil.rmtree(work, ignore_errors=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: ps3gud-updater <job.json>", file=sys.stderr)
        return 64
    logging.basicConfig(
        level=logging.INFO,
        handlers=[
            logging.FileHandler(
                Path(tempfile.gettempdir()) / "ps3gud-updater.log", encoding="utf8"
            )
        ],
        format="%(asctime)s %(levelname)s %(message)s",
    )
    return run(Path(argv[0]))


if __name__ == "__main__":
    sys.exit(main())
