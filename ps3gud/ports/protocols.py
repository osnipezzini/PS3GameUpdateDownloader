"""Ports (typing.Protocols) the use cases depend on."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from ps3gud.domain.models import FsEntry, InstalledGame, InstallResponse, TitleUpdates

ProgressCb = Callable[[int, int], None]  # (bytes_done, bytes_total)


class UpdateSource(Protocol):
    def fetch(self, title_id: str) -> TitleUpdates | None:
        """Return updates for ``title_id`` or None if the server has no metadata.

        Raises ``UpdateSourceError`` on network/parse failures.
        """
        ...


class TitleDB(Protocol):
    version: int

    def get_name(self, title_id: str) -> str | None: ...

    def contains(self, title_id: str) -> bool: ...

    def search(self, query: str, limit: int = 50) -> list[tuple[str, str]]: ...

    def refresh(self) -> bool:
        """Fetch a newer remote DB if available. True if the local DB changed."""
        ...


class ConfigStore(Protocol):
    path: Path

    def load(self) -> dict[str, Any]:
        """Return the full config (defaults merged with stored values)."""
        ...

    def save(self, config: Mapping[str, Any]) -> None: ...


class CredentialStore(Protocol):
    def get_proxy_credentials(self) -> tuple[str | None, str | None]:
        """Return ``(user, password)``."""
        ...

    def set_proxy_credentials(self, user: str, password: str) -> None: ...

    def get_console_password(self) -> str | None: ...

    def set_console_password(self, password: str) -> None: ...


class Downloader(Protocol):
    def download(
        self,
        url: str,
        dest: Path,
        *,
        size: int | None = None,
        sha1: str | None = None,
        progress_cb: ProgressCb | None = None,
        cancel: threading.Event | None = None,
    ) -> None:
        """Stream ``url`` to ``dest`` (resuming a ``.part`` file when possible).

        Raises ``DownloadCancelledError``, ``ChecksumMismatchError`` (file removed) or
        ``DownloadError``.
        """
        ...

    def verify_file(self, path: Path, size: int | None, sha1: str | None) -> bool: ...


@runtime_checkable
class ConsoleFS(Protocol):
    def connect(self) -> None: ...

    def close(self) -> None: ...

    def listdir(self, path: str) -> list[FsEntry]: ...

    def read_file(self, path: str) -> bytes: ...

    def read_range(self, path: str, offset: int, length: int) -> bytes: ...

    def size(self, path: str) -> int | None: ...

    def exists(self, path: str) -> bool: ...

    def makedirs(self, path: str) -> None: ...

    def upload(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCb | None = None,
        resume: bool = True,
        cancel: threading.Event | None = None,
    ) -> None: ...


class PackageInstaller(Protocol):
    def detect(self) -> bool: ...

    def install(self, remote_pkg_path: str, *, keep: bool = True) -> InstallResponse:
        """Ask the console to install ``remote_pkg_path`` (blocks until it answers)."""
        ...

    def installed_version(self, title_id: str) -> str | None:
        """APP_VER of ``title_id`` read over HTTP only (never FTP); None if unknown."""
        ...


class ConsolePower(Protocol):
    def restart(self, mode: str = "soft") -> None:
        """Restart the console. Fire-and-forget; raises ``ConsolePowerError`` if undeliverable."""
        ...

    def shutdown(self) -> None: ...


class GameSource(Protocol):
    def list_games(self) -> list[InstalledGame]: ...
