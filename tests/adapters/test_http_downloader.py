import threading

import pytest

from ps3gud.adapters.http_downloader import HttpDownloader
from ps3gud.ports.errors import ChecksumMismatchError, DownloadCancelledError, DownloadError


class FakeResp:
    def __init__(self, body, status=200, headers=None):
        self.body, self.status_code, self.headers = body, status, headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status_code >= 400 and self.status_code != 416:
            import requests

            raise requests.exceptions.HTTPError(str(self.status_code))

    def iter_content(self, chunk_size):
        for i in range(0, len(self.body), chunk_size):
            yield self.body[i : i + chunk_size]


class FakeSession:
    def __init__(self, body, support_range=True):
        self.body, self.support_range, self.calls = body, support_range, []

    def get(self, url, **kw):
        self.calls.append(kw.get("headers", {}))
        rng = kw.get("headers", {}).get("Range")
        if rng and self.support_range:
            start = int(rng.split("=")[1].rstrip("-"))
            return FakeResp(self.body[start:], 206)
        return FakeResp(self.body)


def test_download_and_verify(tmp_path, pkg):
    data, sha = pkg
    dl = HttpDownloader(session=FakeSession(data), chunk_size=1000)
    seen = []
    dest = tmp_path / "a" / "g.pkg"
    dl.download(
        "http://x/g.pkg",
        dest,
        size=len(data),
        sha1=sha,
        progress_cb=lambda d, t: seen.append((d, t)),
    )
    assert dest.read_bytes() == data
    assert not dest.with_name("g.pkg.part").exists()
    assert seen[-1] == (len(data), len(data))
    assert dl.verify_file(dest, len(data), sha)
    assert not dl.verify_file(dest, len(data) + 1, sha)
    assert not dl.verify_file(dest, len(data), "0" * 40)
    assert dl.verify_file(dest, len(data), None)


def test_checksum_mismatch_removes_file(tmp_path, pkg):
    data, _ = pkg
    dl = HttpDownloader(session=FakeSession(data))
    dest = tmp_path / "g.pkg"
    with pytest.raises(ChecksumMismatchError):
        dl.download("u", dest, size=len(data), sha1="0" * 40)
    assert not dest.exists() and not dest.with_name("g.pkg.part").exists()


def test_corrupt_payload_fails_verification(tmp_path, pkg):
    data, sha = pkg
    bad = b"y" + data[1:]
    dl = HttpDownloader(session=FakeSession(bad))
    with pytest.raises(ChecksumMismatchError):
        dl.download("u", tmp_path / "g.pkg", size=len(bad), sha1=sha)


def test_resume_from_part_file(tmp_path, pkg):
    data, sha = pkg
    dest = tmp_path / "g.pkg"
    dest.with_name("g.pkg.part").write_bytes(data[:2000])
    s = FakeSession(data)
    HttpDownloader(session=s).download("u", dest, size=len(data), sha1=sha)
    assert s.calls[0] == {"Range": "bytes=2000-"}
    assert dest.read_bytes() == data


def test_resume_falls_back_when_server_ignores_range(tmp_path, pkg):
    data, sha = pkg
    dest = tmp_path / "g.pkg"
    dest.with_name("g.pkg.part").write_bytes(data[:2000])
    HttpDownloader(session=FakeSession(data, support_range=False)).download(
        "u", dest, size=len(data), sha1=sha
    )
    assert dest.read_bytes() == data


def test_cancel_keeps_part(tmp_path, pkg):
    data, _ = pkg
    ev = threading.Event()
    dl = HttpDownloader(session=FakeSession(data), chunk_size=1000)

    def cb(done, total):
        ev.set()

    with pytest.raises(DownloadCancelledError):
        dl.download("u", tmp_path / "g.pkg", size=len(data), progress_cb=cb, cancel=ev)
    assert not (tmp_path / "g.pkg").exists()
    assert (tmp_path / "g.pkg.part").exists()


def test_short_download_is_error(tmp_path, pkg):
    data, _ = pkg
    with pytest.raises(DownloadError):
        HttpDownloader(session=FakeSession(data[:-10])).download(
            "u", tmp_path / "g.pkg", size=len(data)
        )
