"""ConsoleFS over FTP (webMAN MOD / IRISMAN / multiMAN servers on a jailbroken PS3)."""

from __future__ import annotations

import contextlib
import ftplib
import io
import logging
import posixpath
import re
import socket
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from ps3gud.domain.models import FsEntry
from ps3gud.ports.errors import (
    ConsoleConnectionError,
    ConsoleFSError,
    ConsolePathNotFoundError,
    UploadCancelledError,
)
from ps3gud.ports.protocols import ProgressCb

log = logging.getLogger(__name__)
T = TypeVar("T")

_UNIX_RE = re.compile(
    r"""^(?P<type>[-dlbcps])(?P<perm>[rwxsStTl-]{9})[+@.]?\s+
        (?:\d+\s+)?                       # link count (optional on some servers)
        (?P<owner>\S+)\s+
        (?:(?P<group>\S+)\s+)?            # group (optional)
        (?P<size>\d+)\s+
        (?P<mon>[A-Za-z]{3})\s+(?P<day>\d{1,2})\s+
        (?P<time>\d{1,2}:\d{2}|\d{4})\s+
        (?P<name>.+?)\s*$""",
    re.VERBOSE,
)
_DOS_RE = re.compile(
    r"^\d{2}-\d{2}-\d{2,4}\s+\d{1,2}:\d{2}\s*(?:[AP]M)?\s+(?P<size><DIR>|\d+)\s+(?P<name>.+?)\s*$",
    re.IGNORECASE,
)


def parse_list_line(line: str) -> FsEntry | None:
    """Parse one LIST line (unix style as served by webMAN/IRISMAN, or DOS style).

    Returns None for headers ("total N"), blank lines, "." / ".." and anything unparsable.
    """
    line = line.rstrip("\r\n")
    if not line.strip() or line.startswith("total "):
        return None
    m = _UNIX_RE.match(line.strip())
    if m:
        name = m.group("name")
        kind = m.group("type")
        if kind == "l" and " -> " in name:
            name = name.split(" -> ", 1)[0]
        if name in (".", ".."):
            return None
        return FsEntry(name=name, is_dir=kind == "d", size=int(m.group("size")))
    m = _DOS_RE.match(line.strip())
    if m:
        name = m.group("name")
        if name in (".", ".."):
            return None
        is_dir = m.group("size").upper() == "<DIR>"
        return FsEntry(name=name, is_dir=is_dir, size=0 if is_dir else int(m.group("size")))
    log.debug("Unparsable LIST line: %r", line)
    return None


class _CancelledError(Exception):
    pass


class _DataOpenError(Exception):
    """A data connection could not be opened (PASV/PORT, connect or accept failed)."""


_BLOCK = 65536
_PATH_ERRORS = ("550", "553")
_DATA_REFUSED = ("500", "502")


def _open_data(ftp: ftplib.FTP, cmd: str, rest: int | None = None) -> socket.socket:
    """Open a data connection for ``cmd``. Path errors pass through unchanged;
    anything else that goes wrong while opening the data channel is reported as
    ``_DataOpenError`` so the caller can decide about active mode."""
    try:
        return ftp.transfercmd(cmd, rest)
    except ftplib.error_perm as exc:
        # 500/502: PASV/PORT refused (not implemented); anything else is about the
        # path or arguments (550 missing, 554 bad REST, ...) and must not flip modes.
        if str(exc).startswith(_DATA_REFUSED):
            raise _DataOpenError(str(exc)) from exc
        raise
    except (OSError, ftplib.error_temp, ftplib.error_reply) as exc:
        raise _DataOpenError(str(exc)) from exc


def _read_lines(ftp: ftplib.FTP, cmd: str) -> list[str]:
    lines: list[str] = []
    conn = _open_data(ftp, cmd)
    with conn, conn.makefile("r", encoding=ftp.encoding, errors="replace") as fp:
        for line in fp:
            lines.append(line.rstrip("\r\n"))
    ftp.voidresp()
    return lines


def _read_bytes(ftp: ftplib.FTP, cmd: str) -> bytes:
    buf = io.BytesIO()
    conn = _open_data(ftp, cmd)
    with conn:
        while data := conn.recv(_BLOCK):
            buf.write(data)
    ftp.voidresp()
    return buf.getvalue()


def _store(
    ftp: ftplib.FTP,
    cmd: str,
    fp: io.BufferedIOBase,
    callback: Callable[[bytes], None] | None,
    rest: int | None,
) -> None:
    conn = _open_data(ftp, cmd, rest)
    with conn:  # a raising callback aborts the transfer; caller must drop the control link
        while buf := fp.read(_BLOCK):
            conn.sendall(buf)
            if callback:
                callback(buf)
    ftp.voidresp()


def _list_dir(ftp: ftplib.FTP, path: str) -> list[FsEntry]:
    ftp.cwd(path)
    return [e for e in map(parse_list_line, _read_lines(ftp, "LIST")) if e is not None]


def _size_on(ftp: ftplib.FTP, path: str) -> int | None:
    """Size of a remote file, or None if missing or a directory."""
    try:
        return ftp.size(path)
    except ftplib.error_perm:
        pass  # SIZE is refused for directories and missing paths; disambiguate via LIST
    parent, name = posixpath.split(path.rstrip("/"))
    try:
        entries = _list_dir(ftp, parent or "/")
    except ftplib.error_perm:
        return None
    for e in entries:
        if e.name == name:
            return None if e.is_dir else e.size
    return None


class Ps3Ftp:
    """Single, reused FTP connection (thread-safe via a lock)."""

    def __init__(
        self,
        host: str,
        port: int = 21,
        user: str = "anonymous",
        password: str = "",
        *,
        timeout: float = 10.0,
        passive: bool = True,
        ftp_factory: Callable[[], ftplib.FTP] = ftplib.FTP,
    ) -> None:
        self.host, self.port = host, int(port)
        self.user, self.password = user or "anonymous", password
        self.timeout = timeout
        self.passive = passive
        self._factory = ftp_factory
        self._ftp: ftplib.FTP | None = None
        self._lock = threading.RLock()
        self._dirty = False

    # ---- connection -----------------------------------------------------------

    def __enter__(self) -> Ps3Ftp:
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def connect(self) -> None:
        with self._lock:
            self._close_quiet()
            ftp = self._factory()
            ftp.encoding = "utf-8"  # webMAN serves UTF-8 names
            try:
                ftp.connect(self.host, self.port, timeout=self.timeout)
                ftp.login(self.user, self.password)
                ftp.set_pasv(self.passive)
                ftp.voidcmd("TYPE I")
            except (OSError, ftplib.Error, EOFError) as exc:
                with contextlib.suppress(Exception):  # noqa: BLE001
                    ftp.close()
                raise ConsoleConnectionError(f"{self.host}:{self.port}: {exc}") from exc
            self._ftp = ftp
            self._dirty = False

    def close(self) -> None:
        with self._lock:
            if self._ftp is not None:
                with contextlib.suppress(OSError, ftplib.Error, EOFError):
                    self._ftp.quit()
            self._close_quiet()

    def _close_quiet(self) -> None:
        if self._ftp is not None:
            with contextlib.suppress(Exception):  # noqa: BLE001
                self._ftp.close()
        self._ftp = None

    def _conn(self) -> ftplib.FTP:
        if self._ftp is None or self._dirty:
            self.connect()
        assert self._ftp is not None
        return self._ftp

    @staticmethod
    def _control_alive(ftp: ftplib.FTP) -> bool:
        try:
            ftp.voidcmd("NOOP")
            return True
        except (OSError, EOFError, ftplib.Error):
            return False

    def _run(self, op: Callable[[ftplib.FTP], T]) -> T:
        """Run ``op``, handling two kinds of trouble:

        * data connection could not be opened while the control channel is still
          alive -> switch to active mode (sticky) and retry on the same connection;
        * control connection dropped / timed out -> reconnect once and retry.
        """
        with self._lock:
            tried_reconnect = False
            tried_active = not self.passive
            while True:
                ftp = self._conn()
                try:
                    return op(ftp)
                except ftplib.error_perm as exc:
                    if str(exc).startswith(_PATH_ERRORS):
                        raise ConsolePathNotFoundError(str(exc)) from exc
                    raise ConsoleFSError(str(exc)) from exc
                except _DataOpenError as exc:
                    if not tried_active and self._control_alive(ftp):
                        tried_active = True
                        self.passive = False
                        ftp.set_pasv(False)
                        log.warning(
                            "Passive data connection failed (%s); switching to active", exc
                        )
                        continue
                    error: Exception = exc
                except (
                    TimeoutError,
                    ConnectionError,
                    EOFError,
                    OSError,
                    ftplib.error_temp,
                    ftplib.error_reply,
                ) as exc:
                    error = exc
                self._dirty = True
                if tried_reconnect:
                    raise ConsoleConnectionError(str(error)) from error
                tried_reconnect = True
                log.info("FTP connection lost (%s); reconnecting", error)

    # ---- ConsoleFS ------------------------------------------------------------

    def listdir(self, path: str) -> list[FsEntry]:
        return self._run(lambda ftp: _list_dir(ftp, path))

    def read_file(self, path: str) -> bytes:
        return self._run(lambda ftp: _read_bytes(ftp, f"RETR {path}"))

    def read_range(self, path: str, offset: int, length: int) -> bytes:
        if length <= 0:
            return b""

        def op(ftp: ftplib.FTP) -> bytes:
            conn = _open_data(ftp, f"RETR {path}", offset or None)
            chunks: list[bytes] = []
            got = 0
            try:
                while got < length:
                    data = conn.recv(min(_BLOCK, length - got))
                    if not data:
                        break
                    chunks.append(data)
                    got += len(data)
            finally:
                conn.close()
            if got < length:  # hit EOF: the transfer completes normally
                with contextlib.suppress(ftplib.error_temp, ftplib.error_reply, ftplib.error_perm):
                    ftp.voidresp()
            else:  # stopped early: server answers 426 (or 226); drain that reply
                self._abort_early(ftp)
            return b"".join(chunks)

        return self._run(op)

    def _abort_early(self, ftp: ftplib.FTP) -> None:
        """Drain the server's reply to a transfer we closed early (426 or 226).

        Any reply, even a 4xx, leaves the control stream in sync. Only a dead
        socket means the connection must be rebuilt on the next call.
        """
        try:
            ftp.voidresp()
        except (OSError, EOFError):
            self._dirty = True
        except (ftplib.error_temp, ftplib.error_reply, ftplib.error_perm):
            pass

    def size(self, path: str) -> int | None:
        return self._run(lambda ftp: _size_on(ftp, path))

    def exists(self, path: str) -> bool:
        with contextlib.suppress(ConsoleFSError):
            if self.size(path) is not None:
                return True
        try:
            self.listdir(path)
            return True
        except ConsolePathNotFoundError:
            return False

    def makedirs(self, path: str) -> None:
        def op(ftp: ftplib.FTP) -> None:
            current = ""
            for part in [p for p in path.split("/") if p]:
                current += "/" + part
                try:
                    ftp.cwd(current)
                except ftplib.error_perm:
                    ftp.mkd(current)

        self._run(op)

    def upload(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCb | None = None,
        resume: bool = True,
        cancel: threading.Event | None = None,
    ) -> None:
        local_path = Path(local_path)
        total = local_path.stat().st_size
        if cancel is not None and cancel.is_set():
            raise UploadCancelledError(str(local_path))
        done = 0

        def on_block(block: bytes) -> None:
            nonlocal done
            done += len(block)
            if progress_cb:
                progress_cb(done, total)
            if cancel is not None and cancel.is_set():
                raise _CancelledError

        def op(ftp: ftplib.FTP) -> None:
            # Re-query the remote size on every attempt: a retry after a dropped
            # transfer must resume from what the server actually holds now.
            nonlocal done
            remote_size = _size_on(ftp, remote_path) if resume else None
            if remote_size == total:
                done = total
                if progress_cb:
                    progress_cb(total, total)
                return
            offset = remote_size if remote_size is not None and 0 < remote_size < total else 0
            done = offset
            with open(local_path, "rb") as fp:
                fp.seek(offset)
                _store(ftp, f"STOR {remote_path}", fp, on_block, offset or None)

        try:
            self._run(op)
        except _CancelledError:
            with self._lock:
                self._dirty = True  # transfer aborted mid-flight; reply stream is out of sync
            raise UploadCancelledError(str(local_path)) from None
