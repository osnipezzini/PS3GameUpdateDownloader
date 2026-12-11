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


# ---- webMAN install ------------------------------------------------------------

INSTALL_WAITING = "waiting"
INSTALL_INSTALLING = "installing"
INSTALL_INSTALLED = "installed"
INSTALL_NOT_CONFIRMED = "not_confirmed"
INSTALL_FAILED = "failed"
INSTALL_SKIPPED = "skipped"  # queue stopped / cancelled before this item
UPLOAD_UPLOADED = "uploaded"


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
