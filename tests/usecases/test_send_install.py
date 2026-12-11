"""Two-phase upload/install against a fake ConsoleFS and a fake webMAN HTTP session."""

from __future__ import annotations

import threading

import pytest
import requests

from ps3gud.adapters.webman_http import WebmanHttp
from ps3gud.domain.models import InstallStatus, summarize_send
from ps3gud.domain.sfo import build_sfo
from ps3gud.ports.errors import ConsoleFSError, ConsolePathNotFoundError
from ps3gud.usecases.send_to_console import SendToConsole, parse_pkg_name
from tests.usecases.fakes import FakeConsoleFS

BASE = "http://ps3"


class Resp:
    def __init__(self, status=200, content=b"", text="webMAN MOD"):
        self.status_code, self.content, self.text = status, content, text
        self.ok = status < 400
        self.headers = {}


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


class FakeSession:
    """Scripted webMAN. ``install_mode``: ok | timeout | error. SFO appears per ``sfo``."""

    def __init__(self, fs=None, clock=None):
        self.fs, self.clock = fs, clock
        self.requests: list[str] = []
        self.install_mode = "ok"
        self.install_times: dict[str, str] = {}
        self.sfo: dict[str, str] = {}  # TITLEID -> APP_VER currently visible
        self.sfo_after: dict[str, tuple[float, str]] = {}  # TITLEID -> (clock time, version)
        self.fs_connected_at_install: list[bool] = []

    def get(self, url, timeout=None):
        self.requests.append(url)
        path = url[len(BASE) :]
        if path.startswith(("/install.ps3/", "/install_ps3/")):
            if self.fs is not None:
                self.fs_connected_at_install.append(self.fs.connected)
            mode = self.install_mode
            if mode == "timeout":
                raise requests.exceptions.ReadTimeout("slow")
            if mode == "error":
                raise requests.exceptions.ConnectionError("boom")
            return Resp()
        if path.startswith("/dev_hdd0/game/"):
            tid = path.split("/")[3]
            ver = self.sfo.get(tid)
            if tid in self.sfo_after and self.clock() >= self.sfo_after[tid][0]:
                ver = self.sfo_after[tid][1]
            if ver is None:
                return Resp(404)
            return Resp(
                200, build_sfo({"TITLE_ID": tid, "TITLE": "T", "CATEGORY": "GD", "APP_VER": ver})
            )
        return Resp()

    def installs(self):
        return [u[len(BASE) :] for u in self.requests if "/install" in u]


class SpyFS(FakeConsoleFS):
    def __init__(self, session_ref):
        super().__init__()
        self.session_ref = session_ref
        self.install_during_upload = False

    def upload(self, *a, **k):
        assert self.connected
        if self.session_ref[0].installs():
            self.install_during_upload = True
        super().upload(*a, **k)


def make(tmp_path, names, *, keep_session_fs=True):
    clock = FakeClock()
    ref = [None]
    fs = SpyFS(ref)
    sess = FakeSession(fs, clock)
    ref[0] = sess
    web = WebmanHttp("ps3", session=sess)
    files = []
    for n in names:
        f = tmp_path / n
        f.write_bytes(b"x")
        files.append(f)
    send = SendToConsole(
        fs,
        web,
        install_timeout=100,
        poll_interval=10,
        verify_grace=20,
        tick=0.01,
        sleep=clock.sleep,
        clock=clock,
    )
    return send, fs, sess, files, clock


def test_parse_pkg_name():
    assert parse_pkg_name("Foo_Bar_BLES02258_01.02.pkg") == ("BLES02258", "01.02")
    assert parse_pkg_name("random.pkg") == (None, None)


def test_no_install_during_upload_and_order(tmp_path):
    send, fs, sess, files, _ = make(
        tmp_path, ["G_BLES02258_01.10.pkg", "G_BLES02258_01.02.pkg", "A_BCUS00001_01.00.pkg"]
    )
    sess.sfo_after = {}
    # versions become visible as soon as the install is requested
    orig = sess.get

    def get(url, timeout=None):
        r = orig(url, timeout)
        if "/install_ps3/" in url:
            name = url.rsplit("/", 1)[1]
            tid, ver = parse_pkg_name(name)
            sess.sfo[tid] = ver
        return r

    sess.get = get
    events = []
    res = send.send(files, events.append, install=True)
    assert not fs.install_during_upload
    assert fs.connected is False
    assert sess.fs_connected_at_install == [False, False, False]
    assert sess.installs() == [
        "/install_ps3/dev_hdd0/packages/A_BCUS00001_01.00.pkg",
        "/install_ps3/dev_hdd0/packages/G_BLES02258_01.02.pkg",
        "/install_ps3/dev_hdd0/packages/G_BLES02258_01.10.pkg",
    ]
    assert all(r.installed and r.install_state == "installed" for r in res)
    assert {r.installed_version for r in res} == {"01.00", "01.02", "01.10"}
    states = [e.state for e in events if isinstance(e, InstallStatus)]
    assert states.count("uploaded") == 3 and states.count("waiting") == 3
    assert states.index("waiting") > max(i for i, s in enumerate(states) if s == "uploaded")


def test_delete_variant_and_no_install_flag(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["G_BLES02258_01.02.pkg"])
    sess.sfo_after["BLES02258"] = (1.0, "01.02")  # appears once the install starts
    send.send(files, install=True, delete_after=True)
    assert sess.installs() == ["/install.ps3/dev_hdd0/packages/G_BLES02258_01.02.pkg"]
    sess.requests.clear()
    send.send(files, install=False)
    assert sess.installs() == []


def test_timeout_then_poll_confirms(tmp_path):
    send, fs, sess, files, clock = make(tmp_path, ["G_BLES02258_01.02.pkg"])
    sess.install_mode = "timeout"
    sess.sfo["BLES02258"] = "01.00"
    sess.sfo_after["BLES02258"] = (35.0, "01.02")
    events = []
    res = send.send(files, events.append, install=True)
    assert res[0].install_state == "installed" and res[0].installed_version == "01.02"
    assert all(
        u.startswith(BASE + "/dev_hdd0/game/BLES02258") or "/install" in u or u == BASE + "/"
        for u in sess.requests
    )
    assert any(
        e.state == "installing" and e.elapsed >= 10 for e in events if isinstance(e, InstallStatus)
    )


def test_timeout_not_confirmed_stops_queue(tmp_path):
    send, fs, sess, files, clock = make(
        tmp_path, ["A_BLES00001_01.00.pkg", "B_BLES00002_01.00.pkg"]
    )
    sess.install_mode = "timeout"
    res = send.send(files, install=True)
    by = {r.local_path.name: r for r in res}
    assert by["A_BLES00001_01.00.pkg"].install_state == "not_confirmed"
    assert by["B_BLES00002_01.00.pkg"].install_state == "not_started"
    assert len(sess.installs()) == 1
    assert all(r.ok for r in res)  # uploads still succeeded
    assert clock.now >= 100


def test_webman_down_aborts_phase2(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["A_BLES00001_01.00.pkg"])
    sess.get = lambda url, timeout=None: (_ for _ in ()).throw(
        requests.exceptions.ConnectTimeout("x")
    )
    res = send.send(files, install=True)
    assert res[0].ok and res[0].install_state == "failed" and "webMAN" in res[0].install_error


def test_cancel_between_items(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["A_BLES00001_01.00.pkg", "B_BLES00002_01.00.pkg"])
    cancel = threading.Event()
    sess.sfo_after.update({"BLES00001": (1.0, "01.00"), "BLES00002": (1.0, "01.00")})
    orig = sess.get

    def get(url, timeout=None):
        if "/install_ps3/" in url:
            cancel.set()  # user presses Cancel during the first install
        return orig(url, timeout)

    sess.get = get
    res = send.send(files, install=True, cancel=cancel)
    assert [r.install_state for r in res] == ["installed", "not_started"]


def test_install_http_error_continues(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["A_BLES00001_01.00.pkg"])
    sess.install_mode = "error"
    res = send.send(files, install=True)
    assert res[0].install_state == "failed"


def test_failed_upload_not_installed(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["A_BLES00001_01.00.pkg"])
    fs.corrupt_uploads = True
    res = send.send(files, install=True)
    assert not res[0].ok and sess.installs() == []


# ---- pre-check / resume / wait logic ----------------------------------------------------------


def _put_installed(fs, tid, ver):
    fs.files[f"/dev_hdd0/game/{tid}/PARAM.SFO"] = build_sfo(
        {"TITLE_ID": tid, "TITLE": "T", "CATEGORY": "GD", "APP_VER": ver}
    )


def test_precheck_skips_versions_not_newer_and_does_not_upload(tmp_path):
    send, fs, sess, files, _ = make(
        tmp_path, ["G_BLES02258_01.10.pkg", "G_BLES02258_01.20.pkg", "G_BLES02258_01.30.pkg"]
    )
    _put_installed(fs, "BLES02258", "01.20")
    sess.sfo["BLES02258"] = "01.20"
    orig = sess.get

    def get(url, timeout=None):
        if "/install_ps3/" in url:
            sess.sfo["BLES02258"] = "01.30"
        return orig(url, timeout)

    sess.get = get
    res = send.send(files, install=True)
    by = {r.local_path.name: r for r in res}
    assert by["G_BLES02258_01.10.pkg"].install_state == "already_installed"
    assert by["G_BLES02258_01.20.pkg"].install_state == "already_installed"
    assert by["G_BLES02258_01.30.pkg"].install_state == "installed"
    assert fs.uploads == ["/dev_hdd0/packages/G_BLES02258_01.30.pkg"]
    assert sess.installs() == ["/install_ps3/dev_hdd0/packages/G_BLES02258_01.30.pkg"]
    s = summarize_send(res)
    assert (s.installed, s.already_installed, s.failed, s.not_started) == (1, 2, 0, 0)


def test_upload_only_run_skips_versions_not_newer_than_installed(tmp_path):
    send, fs, sess, files, _ = make(
        tmp_path, ["G_BLES02258_01.10.pkg", "G_BLES02258_01.20.pkg", "G_BLES02258_01.30.pkg"]
    )
    _put_installed(fs, "BLES02258", "01.20")
    res = send.send(files, install=False)
    by = {r.local_path.name: r for r in res}
    assert by["G_BLES02258_01.10.pkg"].install_state == "already_installed"
    assert by["G_BLES02258_01.20.pkg"].install_state == "already_installed"
    assert by["G_BLES02258_01.30.pkg"].ok and not by["G_BLES02258_01.30.pkg"].installed
    assert fs.uploads == ["/dev_hdd0/packages/G_BLES02258_01.30.pkg"]
    assert sess.installs() == []


def test_precheck_falls_back_to_http_when_ftp_read_fails(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["G_BLES02258_01.10.pkg"])

    def boom(path):
        raise ConsoleFSError("ftp down")

    fs.read_file = boom
    sess.sfo["BLES02258"] = "01.10"
    res = send.send(files, install=True)
    assert res[0].install_state == "already_installed" and fs.uploads == []
    assert sess.installs() == []


def test_not_installed_title_is_uploaded(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["G_BLES02258_01.10.pkg"])
    with pytest.raises(ConsolePathNotFoundError):
        fs.read_file("/dev_hdd0/game/BLES02258/PARAM.SFO")
    sess.sfo_after["BLES02258"] = (0.0, "01.10")
    # first HTTP read (re-check) must say "not installed": make it appear after install
    sess.sfo_after["BLES02258"] = (1.0, "01.10")
    res = send.send(files, install=True)
    assert fs.uploads and res[0].install_state == "installed"


def test_same_size_remote_skips_upload(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["G_BLES02258_01.10.pkg"])
    fs.files["/dev_hdd0/packages/G_BLES02258_01.10.pkg"] = b"x"
    events = []
    res = send.send(files, events.append, install=False)
    assert fs.uploads == [] and res[0].ok and res[0].upload_skipped
    assert [e.state for e in events if isinstance(e, InstallStatus)] == ["on_console"]
    assert summarize_send(res).skipped == 1


def test_remote_name_is_ascii_sanitised(tmp_path):
    send, fs, _, files, _ = make(tmp_path, ["Gran Turismo\u00ae6_[BCUS99247]_01.20.pkg"])
    res = send.send(files)
    assert res[0].remote_path == "/dev_hdd0/packages/Gran_Turismo_6_BCUS99247_01.20.pkg"
    assert res[0].remote_path.isascii()
    assert parse_pkg_name(res[0].remote_path.rsplit("/", 1)[1]) == ("BCUS99247", "01.20")


def test_timeout_late_confirmation_continues_queue(tmp_path):
    send, fs, sess, files, clock = make(
        tmp_path, ["A_BLES00001_01.00.pkg", "B_BLES00002_01.00.pkg"]
    )
    orig = sess.get
    sess.sfo_after["BLES00001"] = (150.0, "01.00")  # past the 100 s limit
    asked = []

    def get(url, timeout=None):
        if "/install_ps3/" in url and url.endswith("A_BLES00001_01.00.pkg"):
            sess.install_mode = "timeout"
        elif "/install_ps3/" in url:
            sess.install_mode = "ok"
            sess.sfo["BLES00002"] = "01.00"
        return orig(url, timeout)

    sess.get = get

    def keep(path):
        asked.append(path.name)
        return True

    res = send.send(files, install=True, keep_waiting=keep)
    assert asked == ["A_BLES00001_01.00.pkg"]
    assert [r.install_state for r in res] == ["installed", "installed"]
    assert len(sess.installs()) == 2
    assert summarize_send(res).failed == 0


def test_stop_marks_remaining_not_started_not_failed(tmp_path):
    send, fs, sess, files, _ = make(
        tmp_path, ["A_BLES00001_01.00.pkg", "B_BLES00002_01.00.pkg", "C_BLES00003_01.00.pkg"]
    )
    sess.install_mode = "timeout"
    res = send.send(files, install=True, keep_waiting=lambda p: False)
    assert [r.install_state for r in res] == ["not_confirmed", "not_started", "not_started"]
    s = summarize_send(res)
    assert (s.unconfirmed, s.not_started, s.failed) == (1, 2, 0)
    assert len(sess.installs()) == 1


def test_recheck_before_install_skips_request(tmp_path):
    send, fs, sess, files, _ = make(tmp_path, ["A_BLES00001_01.00.pkg"])
    # not installed at pre-check time (FTP), but visible over HTTP when the install starts
    sess.sfo["BLES00001"] = "01.00"
    orig_read = fs.read_file
    fs.read_file = lambda path: (_ for _ in ()).throw(ConsolePathNotFoundError(path))
    res = send.send(files, install=True)
    fs.read_file = orig_read
    assert sess.installs() == []
    assert res[0].install_state == "installed" and res[0].installed_version == "01.00"


def test_summary_counts():
    from pathlib import Path

    from ps3gud.domain.models import UploadResult

    def r(state="", ok=True, **kw):
        x = UploadResult(Path("a"), "/a", ok, install_state=state)
        for k, v in kw.items():
            setattr(x, k, v)
        return x

    s = summarize_send(
        [
            r("installed"),
            r("already_installed"),
            r("", upload_skipped=True),
            r("not_started"),
            r("", ok=False, not_started=True),
            r("not_confirmed"),
            r("failed"),
            r("", ok=False, error="boom"),
        ]
    )
    assert (s.installed, s.already_installed, s.skipped) == (1, 1, 1)
    assert (s.not_started, s.unconfirmed, s.failed) == (2, 1, 2)
