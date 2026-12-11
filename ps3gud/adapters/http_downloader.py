"""Streaming HTTP downloader with resume, SHA1 verification and cancellation."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

import requests

from ps3gud.domain.pkg_hash import pkg_sha1
from ps3gud.ports.errors import ChecksumMismatchError, DownloadCancelledError, DownloadError
from ps3gud.ports.protocols import ProgressCb

log = logging.getLogger(__name__)

CHUNK_SIZE = 98304


class HttpDownloader:
    def __init__(
        self,
        *,
        proxies: Callable[[], Mapping[str, str]] | None = None,
        session: requests.Session | None = None,
        timeout: float = 30.0,
        chunk_size: int = CHUNK_SIZE,
    ) -> None:
        self._proxies = proxies or (lambda: {})
        self._session = session or requests.Session()
        self._timeout = timeout
        self._chunk = chunk_size

    def verify_file(self, path: Path, size: int | None, sha1: str | None) -> bool:
        path = Path(path)
        if not path.is_file():
            return False
        if size is not None and path.stat().st_size != int(size):
            return False
        if sha1 is not None:
            return pkg_sha1(path) == sha1.lower()
        return True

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
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        offset = part.stat().st_size if part.exists() else 0
        if size is not None and offset > size:
            part.unlink()
            offset = 0

        if size is None or offset < size:
            self._fetch(url, part, offset, size, progress_cb, cancel)
        elif progress_cb:
            progress_cb(offset, size)

        actual = part.stat().st_size
        if size is not None and actual != size:
            raise DownloadError(f"size mismatch for {dest.name}: got {actual}, expected {size}")
        if sha1 is not None and pkg_sha1(part) != sha1.lower():
            part.unlink(missing_ok=True)
            raise ChecksumMismatchError(f"SHA1 verification failed for {dest.name}")
        os.replace(part, dest)

    def _fetch(
        self,
        url: str,
        part: Path,
        offset: int,
        size: int | None,
        progress_cb: ProgressCb | None,
        cancel: threading.Event | None,
    ) -> None:
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        try:
            with self._session.get(
                url,
                stream=True,
                headers=headers,
                proxies=dict(self._proxies()),
                timeout=self._timeout,
            ) as resp:
                if resp.status_code == 416 and offset:  # stale/invalid partial file
                    part.unlink(missing_ok=True)
                    return self._fetch(url, part, 0, size, progress_cb, cancel)
                resp.raise_for_status()
                resuming = offset > 0 and resp.status_code == 206
                if not resuming:
                    offset = 0
                total = size
                if total is None:
                    length = resp.headers.get("content-length")
                    total = offset + int(length) if length and length.isdigit() else 0
                done = offset
                with open(part, "ab" if resuming else "wb") as f:
                    for chunk in resp.iter_content(chunk_size=self._chunk):
                        if cancel is not None and cancel.is_set():
                            raise DownloadCancelledError(url)
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        if progress_cb:
                            progress_cb(done, total or done)
        except requests.exceptions.RequestException as exc:
            raise DownloadError(f"{url}: {exc}") from exc
