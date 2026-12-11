import hashlib
import io
import json
import sys
import threading
import zipfile

import pytest

from ps3gud import updater_helper
from ps3gud.adapters.github_release import GithubReleaseChecker, ReleaseCheck, archive_suffix
from ps3gud.adapters.http_downloader import HttpDownloader
from ps3gud.ports.errors import DownloadCancelledError
from ps3gud.usecases.self_update import (
    SelfUpdate,
    SelfUpdateError,
    helper_name,
    safe_extract,
)
from tests.adapters.test_http_downloader import FakeSession


def make_zip(files: dict[str, bytes], wrap: str | None = "PS3GameUpdateDownloader") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(f"{wrap}/{name}" if wrap else name, data)
    return buf.getvalue()


def make_check(data: bytes, sha=True) -> ReleaseCheck:
    return ReleaseCheck(
        "new",
        version="v099",
        web_url="w",
        download_url="http://x/PS3GUD-v099-linux64.zip",
        size=len(data),
        sha256_url="http://x/s.sha256" if sha else None,
    )


def updater(tmp_path, data, digest=None, frozen=True):
    texts = {
        "http://x/s.sha256": (digest if digest is not None else hashlib.sha256(data).hexdigest())
    }
    spawned = []
    up = SelfUpdate(
        HttpDownloader(session=FakeSession(data)),
        texts.__getitem__,
        tmp_path / "work",
        install_dir=tmp_path / "install",
        frozen=frozen,
        spawn=lambda *a, **k: spawned.append((a, k)),
    )
    return up, spawned


def test_prepare_extracts_and_unwraps(tmp_path):
    data = make_zip({"ps3gud": b"bin", "loc/en.json": b"{}"})
    up, _ = updater(tmp_path, data)
    prog = []
    staged = up.prepare(make_check(data), lambda d, t: prog.append((d, t)))
    assert (staged.root / "ps3gud").read_bytes() == b"bin"
    assert (staged.root / "loc" / "en.json").exists()
    assert prog and prog[-1][0] == len(data)


def test_not_frozen_refuses(tmp_path):
    data = make_zip({"a": b"1"})
    up, _ = updater(tmp_path, data, frozen=False)
    assert not up.can_self_install
    with pytest.raises(SelfUpdateError, match="not_frozen"):
        up.prepare(make_check(data))


def test_checksum_mismatch(tmp_path):
    data = make_zip({"a": b"1"})
    up, _ = updater(tmp_path, data, digest="0" * 64)
    with pytest.raises(SelfUpdateError, match="checksum"):
        up.prepare(make_check(data))
    assert not (tmp_path / "work" / "update").exists()


def test_no_sha_file_still_ok_and_size_checked(tmp_path):
    data = make_zip({"a": b"1"})
    up, _ = updater(tmp_path, data)
    assert up.prepare(make_check(data, sha=False)).root.is_dir()


def test_cancel(tmp_path):
    data = make_zip({"a": b"x" * 100})
    up, _ = updater(tmp_path, data)
    ev = threading.Event()
    ev.set()
    with pytest.raises(DownloadCancelledError):
        up.prepare(make_check(data), cancel=ev)


def test_zip_slip_rejected(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil", b"x")
    arch = tmp_path / "a.zip"
    arch.write_bytes(buf.getvalue())
    with pytest.raises(SelfUpdateError):
        safe_extract(arch, tmp_path / "out")


def test_install_writes_job_and_spawns(tmp_path):
    data = make_zip({"a": b"1"})
    up, spawned = updater(tmp_path, data)
    (tmp_path / "install").mkdir()
    (tmp_path / "install" / helper_name()).write_bytes(b"#!")
    staged = up.prepare(make_check(data))
    job = up.install(staged, pid=4242)
    cfg = json.loads(job.read_text())
    assert cfg["pid"] == 4242 and cfg["staging"] == str(staged.root)
    assert spawned and spawned[0][0][0][0].startswith(str(staged.work_dir))


@pytest.mark.parametrize(
    ("platform", "expected"),
    [("win32", "ps3gud-updater.exe"), ("linux", "ps3gud-updater")],
)
def test_helper_name_per_platform(monkeypatch, platform, expected):
    assert helper_name(platform) == expected
    monkeypatch.setattr(sys, "platform", platform)
    assert helper_name() == expected


def test_install_without_helper(tmp_path):
    data = make_zip({"a": b"1"})
    up, _ = updater(tmp_path, data)
    with pytest.raises(SelfUpdateError, match="helper_missing"):
        up.install(up.prepare(make_check(data)))


def test_helper_replaces_files_and_preserves_user_data(tmp_path, monkeypatch):
    inst, stage, work = tmp_path / "inst", tmp_path / "stage", tmp_path / "work"
    for d in (inst / "_internal", stage / "_internal", work):
        d.mkdir(parents=True)
    (inst / "ps3gud").write_text("old")
    (inst / "_internal" / "stale.so").write_text("x")
    (inst / "config.json").write_text("mine")
    (stage / "ps3gud").write_text("new")
    (stage / "_internal" / "fresh.so").write_text("y")
    (stage / "config.json").write_text("shipped")
    launched = []
    monkeypatch.setattr(updater_helper.subprocess, "Popen", lambda cmd, **k: launched.append(cmd))
    monkeypatch.setattr(updater_helper.time, "sleep", lambda _s: None)
    job = work / "job.json"
    job.write_text(
        json.dumps(
            {
                "pid": None,
                "install_dir": str(inst),
                "staging": str(stage),
                "work_dir": str(work),
                "relaunch": [str(inst / "ps3gud")],
                "version": "v1",
            }
        )
    )
    assert updater_helper.run(job) == 0
    assert (inst / "ps3gud").read_text() == "new"
    assert (
        not (inst / "_internal" / "stale.so").exists()
        and (inst / "_internal" / "fresh.so").exists()
    )
    assert (inst / "config.json").read_text() == "mine"
    assert launched == [[str(inst / "ps3gud")]] and not work.exists()


def test_helper_wait_for_exit_dead_pid():
    assert updater_helper.wait_for_exit(2**22 - 3, timeout=1)


def test_checker_exposes_asset_size_and_sha(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    suffix = archive_suffix()
    url = f"https://dl/PS3GUD-v2-{suffix}.zip"

    class R:
        def json(self):
            return {
                "tag_name": "v2",
                "body": "log",
                "assets": [
                    {"browser_download_url": url, "size": 123},
                    {"browser_download_url": url + ".sha256", "size": 64},
                ],
            }

    class S:
        def get(self, *a, **k):
            return R()

    c = GithubReleaseChecker({"version": "v1", "author": "a", "repo": "r"}, session=S())
    res = c.check()
    assert (res.status, res.size, res.sha256_url) == ("new", 123, url + ".sha256")
