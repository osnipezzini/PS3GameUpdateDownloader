"""Two-phase upload/install against a fake ConsoleFS and a fake webMAN HTTP session."""

from __future__ import annotations

import threading

import requests

from ps3gud.adapters.webman_http import WebmanHttp
from ps3gud.domain.models import InstallStatus
from ps3gud.domain.sfo import build_sfo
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
    sess.sfo["BLES02258"] = "01.02"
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
    assert by["B_BLES00002_01.00.pkg"].install_state == "skipped"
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
    sess.sfo.update({"BLES00001": "01.00", "BLES00002": "01.00"})
    orig = sess.get

    def get(url, timeout=None):
        if "/install_ps3/" in url:
            cancel.set()  # user presses Cancel during the first install
        return orig(url, timeout)

    sess.get = get
    res = send.send(files, install=True, cancel=cancel)
    assert [r.install_state for r in res] == ["installed", "skipped"]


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
