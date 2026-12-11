from __future__ import annotations

from pathlib import Path

import pytest

from ps3gud.domain.models import (
    InstalledGame,
    InstallStatus,
    Patch,
    ScanProgress,
    TitleUpdates,
    UploadProgress,
    UploadResult,
)
from ps3gud.ports.errors import UpdateSourceError
from ps3gud.ui.viewmodels.main_vm import MainViewModel
from ps3gud.ui.viewmodels.power_vm import PowerViewModel
from ps3gud.ui.viewmodels.queue_vm import QueueViewModel
from ps3gud.ui.viewmodels.scan_vm import STATUS_OK, STATUS_UPDATE, ScanViewModel
from ps3gud.ui.viewmodels.send_vm import SendViewModel
from ps3gud.ui.viewmodels.settings_vm import SettingsViewModel
from ps3gud.ui.workers import BackgroundTask
from ps3gud.usecases.check_updates import UnknownTitleIdError
from ps3gud.usecases.download_queue import DownloadQueue

TIMEOUT = 5000


def patch(tid="BLES00001", ver="01.01", size=10) -> Patch:
    return Patch(tid, ver, size, "0" * 40, f"http://x/{tid}_{ver}.pkg")


class FakeCheck:
    def __init__(self):
        self.updates = TitleUpdates("BLES00001", "Game", [patch(), patch(ver="01.02")])
        self.error: Exception | None = None

    def for_title_id(self, tid):
        if self.error:
            raise self.error
        return self.updates

    def for_games(self, games, cb=None, cancel=None, only_with_updates=True):
        out = []
        for i, g in enumerate(games, 1):
            if cb:
                cb(i, len(games), g)
            if g.title_id == "BLES00001":
                out.append(TitleUpdates(g.title_id, g.title, [patch(ver="01.05")]))
            elif g.title_id == "BLES00002":
                out.append(TitleUpdates(g.title_id, g.title, []))
        return out


# ---- workers ------------------------------------------------------------------------------


def test_background_task_progress_and_result(qtbot):
    task = BackgroundTask()
    seen = []
    task.progress.connect(seen.append)

    def fn(emit, cancel):
        emit(1)
        emit(2)
        return "ok"

    with qtbot.waitSignal(task.finished, timeout=TIMEOUT) as blocker:
        assert task.start(fn)
        assert not task.start(fn)  # busy
    assert blocker.args == ["ok"]
    assert seen == [1, 2]
    assert not task.running


def test_background_task_error(qtbot):
    task = BackgroundTask()
    with qtbot.waitSignal(task.failed, timeout=TIMEOUT) as blocker:
        task.start(lambda e, c: 1 / 0)
    assert isinstance(blocker.args[0], ZeroDivisionError)


def test_background_task_cancel(qtbot):
    task = BackgroundTask()
    with qtbot.waitSignal(task.finished, timeout=TIMEOUT) as blocker:
        task.start(lambda e, c: (c.wait(3), c.is_set())[1])
        task.cancel()
    assert blocker.args == [True]


# ---- main vm -----------------------------------------------------------------------------------


def make_main(check=None, cfg=None, added=None):
    added = added if added is not None else []
    vm = MainViewModel(check or FakeCheck(), lambda p, t: added.append((p, t)) or True, cfg or {})
    return vm, added


def test_search_success(qtbot):
    vm, _ = make_main()
    with qtbot.waitSignal(vm.resultsChanged, timeout=TIMEOUT):
        assert vm.search(" BLES00001 ")
    assert vm.title == "Game" and len(vm.patches) == 2
    assert not vm.busy


def test_search_busy_flag(qtbot):
    vm, _ = make_main()
    states = []
    vm.busyChanged.connect(states.append)
    with qtbot.waitSignal(vm.resultsChanged, timeout=TIMEOUT):
        vm.search("BLES00001")
    qtbot.waitUntil(lambda: states[-1:] == [False], timeout=TIMEOUT)
    assert states[0] is True


@pytest.mark.parametrize("exc", [UnknownTitleIdError("X"), UpdateSourceError("down")])
def test_search_errors_are_nonfatal(qtbot, exc):
    check = FakeCheck()
    check.error = exc
    vm, _ = make_main(check)
    errors = []
    vm.error.connect(errors.append)
    fatal = []
    vm.fatal.connect(fatal.append)
    with qtbot.waitSignal(vm.resultsChanged, timeout=TIMEOUT):
        vm.search("BLES00001")
    assert errors and not fatal and vm.result is None


def test_search_unexpected_error_is_fatal(qtbot):
    check = FakeCheck()
    check.error = RuntimeError("boom")
    vm, _ = make_main(check)
    with qtbot.waitSignal(vm.fatal, timeout=TIMEOUT):
        vm.search("BLES00001")


def test_auto_add_all(qtbot):
    vm, added = make_main(cfg={"add_all_updates_to_queue_automatically": True})
    with qtbot.waitSignal(vm.resultsChanged, timeout=TIMEOUT):
        vm.search("BLES00001")
    assert len(added) == 2


def test_import_rpcs3(qtbot, tmp_path):
    yml = tmp_path / "games.yml"
    yml.write_text("BLES00001: /x\n")

    class Src:
        def __init__(self, path):
            pass

        def list_games(self):
            return [InstalledGame("BLES00001", "G", "01.00", "rpcs3", "/x")]

    added = []
    vm = MainViewModel(
        FakeCheck(), lambda p, t: added.append(p) or True, {}, rpcs3_source_factory=Src
    )
    with qtbot.waitSignal(vm.patchesQueued, timeout=TIMEOUT) as b:
        assert vm.import_rpcs3(str(yml))
    assert b.args == [1] and added[0].version == "01.05"
    assert not vm.import_rpcs3(str(tmp_path / "missing.yml"))


# ---- queue vm -----------------------------------------------------------------------------------


class FakeDownloader:
    def download(self, url, dest, *, size=None, sha1=None, progress_cb=None, cancel=None):
        Path(dest).write_bytes(b"x" * (size or 0))
        if progress_cb:
            progress_cb(size, size)

    def verify_file(self, path, size, sha1):
        return False


def make_queue(tmp_path):
    cfg = {"dldir": str(tmp_path), "verify": False, "storageThresholdNew": 0}
    return QueueViewModel(DownloadQueue(FakeDownloader(), lambda: cfg))


def test_queue_management(qtbot, tmp_path):
    vm = make_queue(tmp_path)
    assert vm.add(patch(ver="01.01"), "G")
    assert not vm.add(patch(ver="01.01"), "G")
    vm.add(patch(ver="01.02"), "G")
    vm.move_down("BLES00001-01.01")
    assert [t.code for t in vm.tasks][0].endswith("01.02")
    vm.remove("BLES00001-01.02")
    assert len(vm.tasks) == 1
    export = tmp_path / "q.txt"
    assert vm.export(str(export)) and "BLES00001" in export.read_text()


def test_queue_run(qtbot, tmp_path):
    vm = make_queue(tmp_path)
    vm.add(patch(ver="01.01"), "G")
    vm.add(patch(ver="01.02"), "G")
    files = []
    vm.fileDownloaded.connect(files.append)
    with qtbot.waitSignal(vm.queueFinished, timeout=TIMEOUT) as b:
        assert vm.start()
    assert b.args[0].finished == 2 and not b.args[0].failed
    assert len(files) == 2 and all(f.is_file() for f in files)
    assert vm.tasks == [] and len(vm.downloaded) == 2


def test_queue_failure_is_reported(qtbot, tmp_path):
    vm = make_queue(tmp_path)
    vm.queue._settings = lambda: {"dldir": str(tmp_path), "storageThresholdNew": 10**9}
    vm.add(patch(), "G")
    errors = []
    vm.error.connect(errors.append)
    with qtbot.waitSignal(vm.queueFinished, timeout=TIMEOUT) as b:
        vm.start()
    assert b.args[0].failed == 1 and errors
    assert len(vm.tasks) == 1


def test_queue_cancel(qtbot, tmp_path):
    from ps3gud.ports.errors import DownloadCancelledError

    class Slow(FakeDownloader):
        def download(self, url, dest, *, cancel=None, **kw):
            cancel.wait(3)
            raise DownloadCancelledError()

    cfg = {"dldir": str(tmp_path), "storageThresholdNew": 0}
    vm = QueueViewModel(DownloadQueue(Slow(), lambda: cfg))
    vm.add(patch(), "G")
    with qtbot.waitSignal(vm.queueFinished, timeout=TIMEOUT) as b:
        vm.start()
        vm.cancel()
    assert b.args[0].cancelled


# ---- scan vm ------------------------------------------------------------------------------------


class FakeScanner:
    def __init__(self, emit):
        self.emit = emit

    def list_games(self):
        self.emit(ScanProgress("/dev_hdd0/game/X", 1, 1))
        return [
            InstalledGame("BLES00001", "A", "01.00", "hdd", "/p"),
            InstalledGame("BLES00002", "B", "01.00", "hdd", "/p"),
            InstalledGame("BLES00003", "C", None, "iso", "/p"),
        ]


def test_scan_flow(qtbot):
    queued, saved = [], []
    vm = ScanViewModel(
        lambda conn, emit, cancel: FakeScanner(emit),
        FakeCheck(),
        lambda p, t: queued.append((p, t)) or True,
        {"console_host": "h"},
        saved.append,
    )
    assert vm.connection_defaults()["console_port"] == 21
    progress = []
    vm.progress.connect(lambda *a: progress.append(a))
    with qtbot.waitSignal(vm.scanFinished, timeout=TIMEOUT) as b:
        assert vm.scan("1.2.3.4", 21, "u", "p")
    assert b.args == [3, 1]
    assert [r.status for r in vm.rows] == [STATUS_UPDATE, STATUS_OK, "unknown"]
    assert vm.rows[0].latest == "01.05"
    assert progress
    assert saved[0]["console_host"] == "1.2.3.4"
    assert vm.add_missing_to_queue() == 1 and queued[0][1] == "A"


def test_scan_requires_host_and_reports_failure(qtbot):
    def boom(conn, emit, cancel):
        raise OSError("refused")

    vm = ScanViewModel(boom, FakeCheck(), lambda p, t: True, {})
    errors = []
    vm.error.connect(errors.append)
    assert not vm.scan("", 21, "", "")
    assert errors
    with qtbot.waitSignal(vm.error, timeout=TIMEOUT):
        vm.scan("h", 21, "", "")
    assert not vm.busy or qtbot.waitUntil(lambda: not vm.busy, timeout=TIMEOUT) is None


# ---- send vm ------------------------------------------------------------------------------------


class FakeSender:
    def __init__(self, fail=False):
        self.fail = fail

    def send(self, paths, cb, cancel, install, delete_after=False, keep_waiting=None):
        out = []
        for i, p in enumerate(paths, 1):
            cb(UploadProgress(p, f"/r/{p.name}", 5, 10, i, len(paths)))
            out.append(
                UploadResult(
                    p,
                    f"/r/{p.name}",
                    not self.fail,
                    "bad" if self.fail else None,
                    installed=install,
                )
            )
        return out


@pytest.fixture
def pkgs(tmp_path):
    a, b = tmp_path / "a.pkg", tmp_path / "sub" / "b.pkg"
    b.parent.mkdir()
    a.write_bytes(b"1")
    b.write_bytes(b"2")
    return [a, b]


def test_send_flow(qtbot, pkgs, tmp_path):
    seen = {}
    cfg = {}

    def factory(install):
        seen["install"] = install
        return FakeSender()

    vm = SendViewModel(factory, lambda: True, cfg)
    vm.discover(tmp_path, [])
    assert sorted(f.name for f in vm.files) == ["a.pkg", "b.pkg"]
    with qtbot.waitSignal(vm.webmanDetected, timeout=TIMEOUT) as b:
        vm.detect_webman()
    assert b.args == [True]
    results, progress = [], []
    vm.fileResult.connect(lambda *a: results.append(a))
    vm.fileProgress.connect(lambda *a: progress.append(a))
    with qtbot.waitSignal(vm.sendFinished, timeout=TIMEOUT) as fin:
        assert vm.start(install=True)
    assert fin.args == [2, 0] and seen["install"] is True
    assert len(results) == 2 and len(progress) == 2 and cfg["console_webman_install"]


def test_send_install_ignored_without_webman_and_failures(qtbot, pkgs):
    seen = {}

    def factory(install):
        seen["install"] = install
        return FakeSender(fail=True)

    vm = SendViewModel(factory, lambda: False, {})
    vm.set_files(pkgs)
    with qtbot.waitSignal(vm.sendFinished, timeout=TIMEOUT) as fin:
        vm.start(install=True)
    assert seen["install"] is False and fin.args == [0, 2]


def test_send_factory_error_reported(qtbot, pkgs):
    def factory(install):
        raise ValueError("console_host is not configured")

    vm = SendViewModel(factory, lambda: False, {})
    vm.set_files(pkgs)
    with qtbot.waitSignal(vm.sendFinished, timeout=TIMEOUT):
        vm.start()


# ---- settings vm --------------------------------------------------------------------------------


def make_settings(tmp_path, keyring_ok=True):
    cfg = {"dldir": str(tmp_path / "dl"), "currentLoc": "en", "storageThresholdNew": 5}
    saved, langs = [], []
    vm = SettingsViewModel(
        cfg, saved.append, lambda c: langs.append(c) or True, [], keyring_ok=keyring_ok
    )
    return vm, saved, langs


def test_settings_apply(qtbot, tmp_path):
    vm, saved, langs = make_settings(tmp_path)
    new = {
        **vm.values(),
        "dldir": str(tmp_path / "x"),
        "currentLoc": "de",
        "storageThresholdNew": "3",
    }
    with qtbot.waitSignal(vm.languageChanged, timeout=TIMEOUT):
        assert vm.apply(new)
    assert saved[0]["storageThresholdNew"] == 3 and langs == ["de"]
    assert (tmp_path / "x").is_dir()


def test_settings_validation(tmp_path):
    vm, saved, _ = make_settings(tmp_path)
    errors = []
    vm.error.connect(errors.append)
    assert not vm.apply({**vm.values(), "dldir": ""})
    assert not vm.apply({**vm.values(), "storageThresholdNew": "abc"})
    assert not vm.apply({**vm.values(), "use_proxy": True, "proxy_ip": "", "proxy_port": ""})
    assert len(errors) == 3 and not saved


def test_settings_no_keyring_disables_proxy(tmp_path):
    vm, saved, _ = make_settings(tmp_path, keyring_ok=False)
    assert vm.apply({**vm.values(), "use_proxy": True, "proxy_ip": "1", "proxy_port": "2"})
    assert saved[0]["use_proxy"] is False


def test_scan_hides_orphans_by_default_and_queues_only_visible(qtbot):
    class Scanner:
        def list_games(self):
            return [
                InstalledGame("BLES00001", "A", "01.00", "hdd", "/p"),
                InstalledGame(
                    "BLES00002", "Orphan", "01.00", "patch_only", "/q", base_present=False
                ),
            ]

    queued = []
    vm = ScanViewModel(
        lambda conn, emit, cancel: Scanner(),
        FakeCheck(),
        lambda p, t: queued.append(t) or True,
        {"console_host": "h"},
    )
    with qtbot.waitSignal(vm.scanFinished, timeout=TIMEOUT):
        vm.scan("h", 21, "", "")
    assert [r.game.title_id for r in vm.visible_rows] == ["BLES00001"]
    assert vm.add_missing_to_queue() == 1 and queued == ["A"]
    vm.set_show_orphans(True)
    assert [r.game.title_id for r in vm.visible_rows] == ["BLES00001", "BLES00002"]
    assert len(vm.visible_rows) == 2


def test_scan_dialog_orphan_checkbox(qtbot):
    from ps3gud.ui.viewmodels.scan_vm import ScanRow
    from ps3gud.ui.views.scan_dialog import ScanDialog

    vm = ScanViewModel(lambda *a: None, FakeCheck(), lambda p, t: True, {})
    dlg = ScanDialog(vm, lambda key, args=None: key)
    qtbot.addWidget(dlg)
    vm.rows = [
        ScanRow(InstalledGame("BLES00001", "A", "01.00", "hdd", "/p")),
        ScanRow(InstalledGame("BLES00002", "O", "01.00", "patch_only", "/q", base_present=False)),
    ]
    vm.rowsChanged.emit()
    assert dlg.model.rowCount() == 1
    dlg.orphans.setChecked(True)
    assert dlg.model.rowCount() == 2


# ---- send vm: install states / power vm ---------------------------------------------------------


class StateSender:
    """Emits the real per-file state sequence, ending with an unconfirmed install."""

    def send(self, paths, cb, cancel, install, delete_after=False, keep_waiting=None):
        p = paths[0]
        cb(UploadProgress(p, "/r/a", 5, 10, 1, 1))
        cb(InstallStatus(p, "uploaded"))
        cb(InstallStatus(p, "waiting"))
        cb(InstallStatus(p, "installing", elapsed=65))
        cb(InstallStatus(p, "not_confirmed"))
        r = UploadResult(p, "/r/a", True)
        r.install_state = "not_confirmed"
        return [r]


def test_send_vm_states_and_restart_suggestion(qtbot, pkgs):
    seen = {}
    vm = SendViewModel(lambda install: StateSender(), lambda: True, seen)
    vm.set_files(pkgs[:1])
    vm.webman = True
    states, restart = [], []
    vm.fileState.connect(lambda p, s, t: states.append((s, t)))
    vm.restartSuggested.connect(lambda: restart.append(1))
    with qtbot.waitSignal(vm.sendFinished, timeout=TIMEOUT):
        vm.start(install=True, delete_after=True)
    assert [s for s, _ in states] == ["uploaded", "waiting", "installing", "not_confirmed"]
    assert states[2][1] == "window_send_state_installing"
    assert restart == [1] and seen["console_webman_delete_pkg"] is True


class FakePower:
    def __init__(self):
        self.calls = []

    def restart(self, mode="soft"):
        self.calls.append(("restart", mode))

    def hard_reboot(self):
        self.calls.append(("hard",))

    def shutdown(self):
        self.calls.append(("shutdown",))


def test_power_vm_runs_off_thread(qtbot):
    fake, hosts = FakePower(), []

    def factory(host):
        hosts.append(host)
        return fake

    vm = PowerViewModel(factory, {"console_host": "ps3"})
    assert vm.available
    for action in ("restart", "hard", "shutdown"):
        with qtbot.waitSignal(vm.powerSent, timeout=TIMEOUT) as sig:
            assert vm.run(action)
        assert sig.args == [action]
    assert fake.calls == [("restart", "soft"), ("hard",), ("shutdown",)] and hosts == ["ps3"] * 3


def test_power_vm_no_host_and_failure(qtbot):
    vm = PowerViewModel(lambda h: FakePower(), {})
    assert not vm.available and not vm.run("restart")

    def boom(host):
        raise RuntimeError("down")

    vm = PowerViewModel(boom, {"console_host": "x"})
    with qtbot.waitSignal(vm.error, timeout=TIMEOUT):
        vm.run("shutdown")
