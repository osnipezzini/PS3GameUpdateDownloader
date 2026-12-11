"""Exceptions crossing port boundaries."""

from __future__ import annotations


class UpdateSourceError(Exception):
    """Update metadata could not be fetched/parsed. ``kind``: network | parse."""

    def __init__(self, message: str, kind: str = "network") -> None:
        super().__init__(message)
        self.kind = kind


class DownloadError(Exception):
    pass


class DownloadCancelledError(DownloadError):
    pass


class ChecksumMismatchError(DownloadError):
    pass


class ConsoleFSError(Exception):
    pass


class ConsolePathNotFoundError(ConsoleFSError):
    pass


class ConsoleConnectionError(ConsoleFSError):
    pass


class UploadCancelledError(ConsoleFSError):
    pass


class ConsolePowerError(Exception):
    """The power command could not even be delivered to the console."""
