from __future__ import annotations

import posixpath
from pathlib import Path

from ps3gud.domain.models import FsEntry
from ps3gud.ports.errors import (
    ConsoleConnectionError,
    ConsolePathNotFoundError,
    UploadCancelledError,
)


class FakeConsoleFS:
    """In-memory ConsoleFS. ``files`` maps absolute path -> bytes."""

    def __init__(self, files: dict[str, bytes] | None = None):
        self.files: dict[str, bytes] = dict(files or {})
        self.dirs: set[str] = set()
        self.connected = False
        self.fail_listing: set[str] = set()
        self.uploads: list[str] = []
        self.corrupt_uploads = False
        self.range_reads = 0

    def _all_dirs(self) -> set[str]:
        out = set(self.dirs)
        for f in self.files:
            p = posixpath.dirname(f)
            while p not in ("", "/"):
                out.add(p)
                p = posixpath.dirname(p)
        return out

    def connect(self):
        self.connected = True

    def close(self):
        self.connected = False

    def listdir(self, path):
        path = path.rstrip("/") or "/"
        if path in self.fail_listing:
            raise ConsoleConnectionError("boom")
        if path not in self._all_dirs():
            raise ConsolePathNotFoundError(path)
        seen: dict[str, FsEntry] = {}
        for f, data in self.files.items():
            if posixpath.dirname(f) == path:
                seen[posixpath.basename(f)] = FsEntry(posixpath.basename(f), False, len(data))
        for d in self._all_dirs():
            if posixpath.dirname(d) == path:
                seen[posixpath.basename(d)] = FsEntry(posixpath.basename(d), True, 0)
        return list(seen.values())

    def read_file(self, path):
        if path not in self.files:
            raise ConsolePathNotFoundError(path)
        return self.files[path]

    def read_range(self, path, offset, length):
        self.range_reads += 1
        if path not in self.files:
            raise ConsolePathNotFoundError(path)
        return self.files[path][offset : offset + length]

    def size(self, path):
        return len(self.files[path]) if path in self.files else None

    def exists(self, path):
        return path in self.files or path in self._all_dirs()

    def makedirs(self, path):
        self.dirs.add(path.rstrip("/"))

    def upload(self, local_path, remote_path, progress_cb=None, resume=True, cancel=None):
        data = Path(local_path).read_bytes()
        if cancel is not None and cancel.is_set():
            raise UploadCancelledError(remote_path)
        if progress_cb:
            progress_cb(len(data) // 2, len(data))
            progress_cb(len(data), len(data))
        self.files[remote_path] = data[:-1] if self.corrupt_uploads else data
        self.uploads.append(remote_path)
