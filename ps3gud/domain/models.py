"""Plain data types shared by use cases, ports and adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Patch:
    title_id: str
    version: str
    size: int
    sha1: str
    url: str
    ps3_system_ver: str = "1.1000"
    title: str | None = None

    @property
    def code(self) -> str:
        return f"{self.title_id}-{self.version}"


@dataclass
class TitleUpdates:
    title_id: str
    title: str
    patches: list[Patch] = field(default_factory=list)


@dataclass
class InstalledGame:
    title_id: str
    title: str
    installed_version: str | None
    source: str  # "hdd" | "games_folder" | "iso" | "disc" | "patch_only" | "rpcs3"
    path: str
    base_present: bool = True  # False: only a patch was found (e.g. physical disc not inserted)


@dataclass(frozen=True)
class FsEntry:
    name: str
    is_dir: bool
    size: int = 0


@dataclass
class DownloadTask:
    patch: Patch
    title: str
    dest: Path | None = None  # resolved when the queue runs

    @property
    def code(self) -> str:
        return self.patch.code

    @property
    def title_id(self) -> str:
        return self.patch.title_id

    @property
    def size(self) -> int:
        return self.patch.size


# ---- download progress events -------------------------------------------------


@dataclass(frozen=True)
class TaskStarted:
    task: DownloadTask
    index: int
    total: int


@dataclass(frozen=True)
class DownloadProgress:
    task: DownloadTask
    bytes_done: int
    bytes_total: int
    speed: float = 0.0  # bytes per second


@dataclass(frozen=True)
class TaskSkipped:
    task: DownloadTask
    reason: str  # "already_downloaded" | "already_downloaded_verified"


@dataclass(frozen=True)
class TaskFinished:
    task: DownloadTask
    path: Path
    verified: bool


@dataclass(frozen=True)
class TaskFailed:
    task: DownloadTask
    error: str
    reason: str = "error"  # "error" | "verify" | "disk_space" | "threshold" | "dir"


@dataclass(frozen=True)
class QueueFinished:
    total: int
    finished: int
    skipped: int
    failed: int
    cancelled: bool = False


DownloadEvent = (
    TaskStarted | DownloadProgress | TaskSkipped | TaskFinished | TaskFailed | QueueFinished
)


# ---- scan / upload events -----------------------------------------------------


@dataclass(frozen=True)
class ScanProgress:
    message: str
    done: int = 0
    total: int = 0


@dataclass(frozen=True)
class UploadProgress:
    local_path: Path
    remote_path: str
    bytes_done: int
    bytes_total: int
    index: int = 1
    count: int = 1


@dataclass
class UploadResult:
    local_path: Path
    remote_path: str
    ok: bool
    error: str | None = None
    installed: bool = False
    install_state: str = ""  # one of the INSTALL_* constants, "" when no install was requested
    install_error: str | None = None
    installed_version: str | None = None  # APP_VER read back from the console
    upload_skipped: bool = False  # same-size file was already on the console
    not_started: bool = False  # queue stopped/cancelled before this item (not a failure)


# ---- webMAN install ------------------------------------------------------------

INSTALL_WAITING = "waiting"
INSTALL_INSTALLING = "installing"
INSTALL_INSTALLED = "installed"
INSTALL_NOT_CONFIRMED = "not_confirmed"
INSTALL_FAILED = "failed"
INSTALL_ALREADY = "already_installed"  # console APP_VER >= pkg version (nothing sent)
INSTALL_NOT_STARTED = "not_started"  # queue stopped / cancelled before this item
UPLOAD_UPLOADED = "uploaded"
UPLOAD_ON_CONSOLE = "on_console"  # same-size file already there, upload skipped


@dataclass(frozen=True)
class InstallStatus:
    """Per-file state event emitted by ``SendToConsole`` (besides ``UploadProgress``)."""

    local_path: Path
    state: str
    elapsed: float = 0.0
    version: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class InstallResponse:
    """Outcome of one webMAN install request. ``status``: ok | timeout | failed."""

    status: str
    error: str | None = None


@dataclass(frozen=True)
class SendSummary:
    """Per-outcome counts of one send run. ``failed`` only counts real errors."""

    installed: int = 0
    already_installed: int = 0
    skipped: int = 0  # uploaded earlier (same size on console), nothing else requested
    not_started: int = 0
    unconfirmed: int = 0  # install requested, version never confirmed
    failed: int = 0
    uploaded: int = 0  # items that are on the console (ok)


def summarize_send(results: list[UploadResult]) -> SendSummary:
    c = dict.fromkeys(SendSummary.__dataclass_fields__, 0)
    for r in results:
        if not r.ok:
            c["not_started" if r.not_started else "failed"] += 1
            continue
        c["uploaded"] += 1
        state = r.install_state
        if state == INSTALL_INSTALLED:
            c["installed"] += 1
        elif state == INSTALL_ALREADY:
            c["already_installed"] += 1
        elif state == INSTALL_NOT_STARTED:
            c["not_started"] += 1
        elif state == INSTALL_NOT_CONFIRMED:
            c["unconfirmed"] += 1
        elif state == INSTALL_FAILED:
            c["failed"] += 1
        elif r.upload_skipped and not state:
            c["skipped"] += 1
    return SendSummary(**c)
