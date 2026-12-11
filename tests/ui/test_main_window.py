from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt

from ps3gud.app_context import PROJECT_ROOT, build_context
from ps3gud.domain.models import Patch, TitleUpdates
from ps3gud.ui.app import create_window
from ps3gud.ui.workers import QtLogHandler
from tests.ui.test_viewmodels import FakeCheck


class MemoryCredentials:
    """In-memory stand-in for the OS keyring: never touches a real secret service."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get_proxy_credentials(self):
        return self.values.get("proxy_user"), self.values.get("proxy_pass")

    def set_proxy_credentials(self, user, password) -> None:
        self.values.update(proxy_user=user, proxy_pass=password)

    def get_console_password(self):
        return self.values.get("console_pass")

    def set_console_password(self, password) -> None:
        self.values["console_pass"] = password


def make_window(tmp_path):
    ctx = build_context(
        config_path=tmp_path / "config.json",
        legacy_config_path=None,
        titledb_path=tmp_path / "titledb.json",
        bundled_titledb=PROJECT_ROOT / "titledb.json",
        release_file=None,
        credentials=MemoryCredentials(),
    )
    ctx.config["dldir"] = str(tmp_path / "dl")
    handler = QtLogHandler()
    return ctx, handler, create_window(ctx, handler)


def test_main_window_constructs_and_searches(qtbot, tmp_path):
    ctx, handler, win = make_window(tmp_path)
    qtbot.addWidget(win)
    win.show()
    win.main_vm._check = FakeCheck()
    assert win.windowTitle().startswith("PS3 Game Update Downloader")
    win.title_id.setText("BLES00001")
    with qtbot.waitSignal(win.main_vm.resultsChanged, timeout=5000):
        win.search_btn.click()
    assert win.patch_model.rowCount() == 2
    assert win.queue_btn.isEnabled()
    win.queue_btn.click()
    assert len(ctx.queue) == 2
    win._show("queue")
    win._show("scan")
    win._show("send")
    assert win._dialogs["queue"].model.rowCount() == 2
    assert win._dialogs["send"].webman.isEnabled() is False


def test_log_dock_receives_records(qtbot, tmp_path):
    _ctx, handler, win = make_window(tmp_path)
    qtbot.addWidget(win)
    logger = logging.getLogger("ps3gud.test")
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        with qtbot.waitSignal(handler.record, timeout=2000):
            logger.info("hello dock")
    finally:
        logger.removeHandler(handler)
    assert "hello dock" in win.log_view.toPlainText()


def test_dialogs_construct(qtbot, tmp_path):
    from ps3gud.ui.views.settings_dialog import SettingsDialog

    _ctx, _h, win = make_window(tmp_path)
    qtbot.addWidget(win)
    dlg = SettingsDialog(win.settings_vm, win.tr_, win)
    qtbot.addWidget(dlg)
    values = dlg.collect()
    assert values["currentLoc"] == "en" and values["console_port"] == 21
    dlg._save()
    assert (tmp_path / "config.json").exists()


def test_language_switch_retranslates(qtbot, tmp_path):
    ctx, _h, win = make_window(tmp_path)
    qtbot.addWidget(win)
    win._show("queue")
    win._show("scan")
    win._show("send")
    before = win.search_btn.text()
    assert ctx.loc.set_language("de")
    win.retranslate()
    assert win.search_btn.text() != before
    assert win._dialogs["scan"].scan_btn.text()  # falls back to en for untranslated keys


def test_large_byte_counts_reach_progress_bars(qtbot, tmp_path):
    """Sizes above 2**31 / 2**32 must cross the Qt signals without OverflowError."""
    from pathlib import Path

    ctx, _h, win = make_window(tmp_path)
    qtbot.addWidget(win)
    total = 25_000_000_000
    win.queue_vm._cur = None
    win._cur_index = (1, 1)
    win._show("queue")
    win._show("send")
    for done, expected in (
        (0, 0),
        (3_000_000_000, 12),
        (total // 2, 50),
        (total, 100),
        (total * 2, 100),
    ):
        win.queue_vm.taskProgress.emit("BLES00001", done, total, 5e9)
        assert win.progress.value() == expected
        assert win._dialogs["queue"].bar.value() == expected
    win.queue_vm.taskProgress.emit("X", 5_000_000_000, 0, 0.0)  # unknown total
    assert win.progress.value() == 0
    send = win._dialogs["send"]
    p = Path("a.pkg")
    send.model.set_files([p])
    win.send_vm.fileProgress.emit(p, total // 4, total)
    assert send.bar.value() == 25


def test_console_power_menu(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    ctx, _h, win = make_window(tmp_path)
    qtbot.addWidget(win)
    acts = (win.act_restart, win.act_hard, win.act_shutdown)
    win._update_state()
    assert not any(a.isEnabled() for a in acts)  # no console host configured

    ctx.config["console_host"] = "ps3.invalid"
    win._update_state()
    assert all(a.isEnabled() for a in acts)

    calls = []

    class FakePower:
        def restart(self, mode="soft"):
            calls.append(("restart", mode))

        def hard_reboot(self):
            calls.append(("hard",))

        def shutdown(self):
            calls.append(("shutdown",))

    win.power_vm._factory = lambda host: FakePower()
    infos = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: infos.append(a[2]))

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    win.act_restart.trigger()
    assert not win.power_vm.busy and calls == []

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    with qtbot.waitSignal(win.power_vm.powerSent, timeout=5000):
        win.act_hard.trigger()
    assert calls == [("hard",)]
    qtbot.waitUntil(lambda: bool(infos), timeout=2000)
    assert "HEN" in infos[0]

    # scan dialog buttons follow the host field
    win._show("scan")
    dlg = win._dialogs["scan"]
    dlg.host.setText("")
    assert not dlg.restart_btn.isEnabled()
    dlg.host.setText("1.2.3.4")
    assert dlg.restart_btn.isEnabled() and dlg.shutdown_btn.isEnabled()
    with qtbot.waitSignal(win.power_vm.powerSent, timeout=5000):
        dlg.shutdown_btn.click()
    assert calls[-1] == ("shutdown",)


def test_send_dialog_delete_checkbox_and_restart_hint(qtbot, tmp_path):
    ctx, _h, win = make_window(tmp_path)
    qtbot.addWidget(win)
    win._show("send")
    dlg = win._dialogs["send"]
    assert not dlg.delete_pkg.isChecked() and not dlg.delete_pkg.isEnabled()
    win.send_vm.webman = True
    win.send_vm.webmanDetected.emit(True)
    dlg.webman.setChecked(True)
    assert dlg.delete_pkg.isEnabled()
    assert not dlg.restart_btn.isVisibleTo(dlg)
    win.send_vm.restartSuggested.emit()
    assert dlg.restart_btn.isVisibleTo(dlg)
    p = Path("a.pkg")
    dlg.model.set_files([p])
    win.send_vm.fileState.emit(p, "installing", "Installing... 0:10")
    assert dlg.model.state[p] == "Installing... 0:10"


def _webman_send_dialog(qtbot, tmp_path):
    ctx, _h, win = make_window(tmp_path)
    qtbot.addWidget(win)
    win._show("send")
    dlg = win._dialogs["send"]
    win.send_vm.webman = True
    win.send_vm.webmanDetected.emit(True)
    return ctx, dlg


def test_webman_install_off_by_default(qtbot, tmp_path):
    ctx, dlg = _webman_send_dialog(qtbot, tmp_path)
    assert ctx.config["console_webman_install"] is False
    assert dlg.webman.isEnabled() and not dlg.webman.isChecked()
    assert not dlg.install_warning.isVisible()


def test_webman_install_needs_warning_yes(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    _ctx, dlg = _webman_send_dialog(qtbot, tmp_path)
    asked = []

    def ask_yes(*args, **kwargs):
        asked.append(args[2])
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "warning", ask_yes)
    dlg.webman.click()
    assert len(asked) == 1 and "HEN" in asked[0]
    assert dlg.webman.isChecked()
    dlg.show()
    assert dlg.install_warning.isVisible()
    dlg.webman.click()  # unchecking hides the warning again and asks nothing
    assert not dlg.webman.isChecked() and len(asked) == 1
    assert not dlg.install_warning.isVisible()


def test_webman_install_no_keeps_it_unchecked(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    _ctx, dlg = _webman_send_dialog(qtbot, tmp_path)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.No)
    dlg.webman.click()
    assert not dlg.webman.isChecked()
    assert not dlg.install_warning.isVisible()


def test_webman_install_not_remembered(tmp_path):
    from ps3gud.adapters.config_json import JsonConfigStore
    from ps3gud.domain.settings import DEFAULTS

    path = tmp_path / "config.json"
    store = JsonConfigStore(path, legacy_path=None)
    cfg = store.load()
    cfg["console_webman_install"] = True
    store.save(cfg)
    assert "console_webman_install" not in path.read_text(encoding="utf8")
    assert (
        JsonConfigStore(path, legacy_path=None).load()["console_webman_install"]
        is DEFAULTS["console_webman_install"]
    )


def test_search_box_name_completer_and_title_column(qtbot, tmp_path):
    _ctx, _h, win = make_window(tmp_path)
    qtbot.addWidget(win)
    win.show()
    win.main_vm._titledb = type(
        "T", (), {"search": lambda self, q, limit=50: [("BLUS30443", "Uncharted 2")]}
    )()
    win.main_vm._check = type(
        "C",
        (),
        {
            "for_title_id": lambda self, tid: TitleUpdates(
                tid, "", [Patch(tid, "01.00", 5, "0" * 40, "u")]
            )
        },
    )()
    with qtbot.waitSignal(win.main_vm.suggestionsChanged, timeout=2000):
        win.title_id.setText("uncharted")
        win.main_vm.query_changed("uncharted")
    assert win._suggest_model.stringList() == ["Uncharted 2 [BLUS30443]"]
    assert win.patch_model.headerData(0, Qt.Orientation.Horizontal) == win.tr_(
        "window_main_search_table_titleid"
    )
    with qtbot.waitSignal(win.main_vm.resultsChanged, timeout=2000):
        win._pick_suggestion("Uncharted 2 [BLUS30443]")
    assert win.title_id.text() == "uncharted"
    assert win.patch_model.rowCount() == 1
    assert win.patch_model.data(win.patch_model.index(0, 0)) == "BLUS30443"
