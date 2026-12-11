"""Main window: search, results, download progress, log dock, toolbar."""

from __future__ import annotations

import logging
import webbrowser

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtGui import QAction, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QCompleter,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableView,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ps3gud.domain.settings import format_size, percent
from ps3gud.ui.models import PatchModel
from ps3gud.ui.viewmodels.main_vm import MainViewModel
from ps3gud.ui.viewmodels.power_vm import PowerViewModel
from ps3gud.ui.viewmodels.queue_vm import QueueViewModel
from ps3gud.ui.viewmodels.scan_vm import ScanViewModel
from ps3gud.ui.viewmodels.send_vm import SendViewModel
from ps3gud.ui.viewmodels.settings_vm import SettingsViewModel
from ps3gud.ui.views._tr import Texts
from ps3gud.ui.views.power_ui import confirm_and_run, notify_sent
from ps3gud.ui.views.queue_widget import QueueWidget
from ps3gud.ui.views.release_dialog import ReleaseDialog
from ps3gud.ui.views.scan_dialog import ScanDialog
from ps3gud.ui.views.send_dialog import SendDialog
from ps3gud.ui.views.settings_dialog import KEYRING_URL, SettingsDialog

log = logging.getLogger("ps3gud.ui")


class MainWindow(QMainWindow):
    def __init__(
        self,
        *,
        tr,  # noqa: ANN001  callable(key, args=()) -> str
        main_vm: MainViewModel,
        queue_vm: QueueViewModel,
        scan_vm: ScanViewModel,
        send_vm: SendViewModel,
        power_vm: PowerViewModel,
        settings_vm: SettingsViewModel,
        config: dict,
        save_config=None,  # noqa: ANN001
        version: str = "",
        log_handler=None,  # noqa: ANN001
    ) -> None:
        super().__init__()
        self.tr_, self.texts = tr, Texts(tr)
        self.main_vm, self.queue_vm, self.scan_vm = main_vm, queue_vm, scan_vm
        self.send_vm, self.settings_vm, self.power_vm = send_vm, settings_vm, power_vm
        self.config, self._save_config, self.version = config, save_config, version
        self._dialogs: dict[str, QWidget] = {}
        self._cur_index = (0, 0)
        self.resize(1000, 680)

        # ---- central widget -----------------------------------------------------
        self.label_id = QLabel()
        self.title_id = QLineEdit()
        self.title_id.setMaxLength(32)
        self._suggest_model = QStringListModel(self)
        self._completer = QCompleter(self._suggest_model, self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.title_id.setCompleter(self._completer)
        self.search_btn = QPushButton()
        self.game_label = QLabel()
        self.patch_model = PatchModel(
            lambda: [
                self.tr_("window_main_search_table_titleid"),
                self.tr_("window_select_table_ver"),
                self.tr_("window_select_table_size"),
                self.tr_("window_select_table_sysver"),
            ],
            self,
        )
        self.table = QTableView()
        self.table.setModel(self.patch_model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.help_label = QLabel()
        self.download_btn, self.queue_btn = QPushButton(), QPushButton()
        self.progress_label = QLabel()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.cancel_dl = QPushButton()
        self.cancel_dl.setVisible(False)

        top = QHBoxLayout()
        top.addWidget(self.title_id, 1)
        top.addWidget(self.search_btn)
        btns = QHBoxLayout()
        btns.addWidget(self.help_label, 1)
        btns.addWidget(self.download_btn)
        btns.addWidget(self.queue_btn)
        prog = QHBoxLayout()
        prog.addWidget(self.progress, 1)
        prog.addWidget(self.cancel_dl)
        lay = QVBoxLayout()
        for item in (
            self.label_id,
            top,
            self.game_label,
            self.table,
            btns,
            self.progress_label,
            prog,
        ):
            lay.addLayout(item) if hasattr(item, "addWidget") else lay.addWidget(item)
        central = QWidget()
        central.setLayout(lay)
        self.setCentralWidget(central)

        # ---- toolbar / menu -----------------------------------------------------
        self.toolbar = QToolBar()
        self.toolbar.setMovable(False)
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(self.toolbar)
        self.act_search = self._action("window_main_enter_btn", self._search)
        self.act_scan = self._action("window_scan_btn", lambda: self._show("scan"))
        self.act_queue = self._action("window_main_queue_btn", lambda: self._show("queue"))
        self.act_send = self._action("window_send_btn", lambda: self._show("send"))
        self.act_rpcs3 = self._action("window_main_rpcs3import_btn", self._import_rpcs3)
        self.act_settings = self._action("window_main_config_btn", self.open_settings)
        self.act_exit = self._action("window_main_exit_btn", self.close)
        self.act_restart = self._action("window_console_restart", lambda: self._power("restart"))
        self.act_hard = self._action("window_console_hard", lambda: self._power("hard"))
        self.act_shutdown = self._action(
            "window_console_shutdown", lambda: self._power("shutdown")
        )
        for a in (
            self.act_search,
            self.act_scan,
            self.act_queue,
            self.act_send,
            self.act_rpcs3,
            self.act_settings,
        ):
            self.toolbar.addAction(a)
        self.toolbar.addSeparator()
        for a in (self.act_restart, self.act_hard, self.act_shutdown):
            self.toolbar.addAction(a)
        self.menu_file = self.menuBar().addMenu("")
        for a in (self.act_search, self.act_scan, self.act_queue, self.act_send, self.act_rpcs3):
            self.menu_file.addAction(a)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.act_settings)
        self.menu_file.addAction(self.act_exit)
        self.menu_console = self.menuBar().addMenu("")
        for a in (self.act_restart, self.act_hard, self.act_shutdown):
            self.menu_console.addAction(a)
        self.act_about = self._action("window_main_title", self._about)
        self.menu_help = self.menuBar().addMenu("?")
        self.menu_help.addAction(self.act_about)
        self.menu_help.addAction(
            self._action("window_update_check_action", self.check_for_updates)
        )

        # ---- log dock -----------------------------------------------------------
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.dock = QDockWidget()
        self.dock.setWidget(self.log_view)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.dock)
        self.menuBar().addAction(self.dock.toggleViewAction())
        if log_handler is not None:
            log_handler.record.connect(self.append_log)

        # ---- texts ---------------------------------------------------------------
        t = self.texts
        t.bind(self.label_id.setText, "window_main_search_label")
        t.bind(self.title_id.setPlaceholderText, "window_main_search_placeholder")
        t.bind(self.search_btn.setText, "window_main_enter_btn")
        t.bind(self.download_btn.setText, "window_select_download_btn")
        t.bind(self.queue_btn.setText, "window_select_queue_btn")
        t.bind(self.help_label.setText, "window_select_help_label")
        t.bind(self.cancel_dl.setText, "window_select_cancel_btn")
        t.bind(self.dock.setWindowTitle, "window_main_title")
        t.bind(self.menu_file.setTitle, "window_main_title")
        t.bind(self.menu_console.setTitle, "window_console_menu")
        self.dock.setWindowTitle("Log")
        self._set_title()

        # ---- wiring ---------------------------------------------------------------
        self.title_id.returnPressed.connect(self._search)
        self.title_id.textEdited.connect(self.main_vm.query_changed)
        self._completer.activated[str].connect(self._pick_suggestion)
        main_vm.suggestionsChanged.connect(self._show_suggestions)
        self.search_btn.clicked.connect(self._search)
        self.download_btn.clicked.connect(self._download_selected)
        self.queue_btn.clicked.connect(self._queue_selected)
        self.cancel_dl.clicked.connect(queue_vm.cancel)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_state())
        main_vm.resultsChanged.connect(self._results_changed)
        main_vm.busyChanged.connect(self._update_state)
        main_vm.releaseFound.connect(self.show_release)
        for vm in (main_vm, queue_vm, scan_vm, send_vm, settings_vm, power_vm):
            vm.message.connect(lambda s: self.statusBar().showMessage(s, 10000))
            vm.error.connect(lambda s: self.statusBar().showMessage(s, 15000))
            vm.fatal.connect(self._fatal)
        queue_vm.busyChanged.connect(self._update_state)
        queue_vm.overall.connect(lambda i, n: setattr(self, "_cur_index", (i, n)))
        queue_vm.taskProgress.connect(self._dl_progress)
        queue_vm.queueFinished.connect(lambda _r: self.progress_label.clear())
        scan_vm.busyChanged.connect(self._update_state)
        send_vm.busyChanged.connect(self._update_state)
        power_vm.busyChanged.connect(self._update_state)
        power_vm.powerSent.connect(lambda a: notify_sent(self, self.tr_, a))
        scan_vm.scanFinished.connect(lambda *_: self._update_state())
        self.menu_console.aboutToShow.connect(self._update_state)
        settings_vm.languageChanged.connect(lambda _c: self.retranslate())
        self._update_state()

    # ---- construction helpers ------------------------------------------------------------

    def _action(self, key: str, slot) -> QAction:  # noqa: ANN001
        act = QAction(self)
        self.texts.bind(act.setText, key)
        act.triggered.connect(lambda _checked=False: slot())
        return act

    def _set_title(self) -> None:
        self.setWindowTitle(f"{self.tr_('window_main_title')} {self.version}".strip())

    # ---- state ------------------------------------------------------------------------------

    def _update_state(self, *_: object) -> None:
        busy = self.main_vm.busy
        has_sel = self.table.selectionModel().hasSelection()
        self.search_btn.setEnabled(not busy)
        self.act_search.setEnabled(not busy)
        self.title_id.setEnabled(not busy)
        self.act_rpcs3.setEnabled(not busy)
        self.download_btn.setEnabled(has_sel and not busy and not self.queue_vm.busy)
        self.queue_btn.setEnabled(has_sel and not busy)
        self.cancel_dl.setVisible(self.queue_vm.busy)
        self.act_scan.setEnabled(not self.scan_vm.busy)
        self.act_send.setEnabled(not self.send_vm.busy)
        power_ok = self.power_vm.available
        for a in (self.act_restart, self.act_hard, self.act_shutdown):
            a.setEnabled(power_ok)
        if not self.queue_vm.busy:
            self.progress.setValue(0)

    def _results_changed(self) -> None:
        self.patch_model.set_rows(self.main_vm.patches)
        results = self.main_vm.results
        if len(results) == 1:
            self.game_label.setText(
                self.tr_("window_select_text_label", [self.main_vm.title, self.main_vm.title_id])
            )
        elif results:
            self.game_label.setText(
                self.tr_("window_main_search_results_label", [len(results), self.main_vm.query])
            )
        else:
            self.game_label.clear()
        if results:
            self.table.selectAll()
        self._update_state()

    def _selected_patches(self):  # noqa: ANN202
        rows = sorted(i.row() for i in self.table.selectionModel().selectedRows())
        return [self.patch_model.row_at(r) for r in rows]

    # ---- slots ---------------------------------------------------------------------------------

    def _search(self) -> None:
        self.main_vm.search(self.title_id.text())

    def _show_suggestions(self, pairs: list) -> None:
        self._suggest_model.setStringList([f"{name} [{tid}]" for tid, name in pairs])
        if not pairs:
            self._completer.popup().hide()
        elif self.title_id.hasFocus():
            self._completer.complete()

    def _pick_suggestion(self, _label: str) -> None:
        # The line edit already took the picked label; restore what was typed
        # and check every title that matches it.
        self.title_id.setText(self.main_vm.typed_query)
        self._search()

    def _queue_selected(self) -> None:
        self.main_vm.queue_patches(self._selected_patches())

    def _download_selected(self) -> None:
        self._queue_selected()
        self.queue_vm.start()

    def _import_rpcs3(self) -> None:
        start = self.config.get("rpcs3_games_yml") or ""
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr_("window_rpcs3import_label"), start, "games.yml (games.yml);;*"
        )
        if path:
            self.main_vm.import_rpcs3(path)

    def _dl_progress(self, code: str, done: object, total: object, speed: float) -> None:
        pct = percent(int(done), int(total))
        self.progress.setValue(pct)
        idx = self._cur_index
        self.progress_label.setText(
            self.tr_(
                "window_main_progress_label",
                [
                    f"{idx[0]}/{idx[1]}",
                    format_size(done),
                    format_size(total),
                    pct,
                    f"{format_size(speed)}/s",
                ],
            )
        )

    def append_log(self, level: int, text: str) -> None:
        self.log_view.appendPlainText(text)
        self.log_view.moveCursor(QTextCursor.MoveOperation.End)

    def _fatal(self, text: str) -> None:
        QMessageBox.critical(self, self.tr_("window_main_title"), text)

    def _power(self, action: str) -> None:
        confirm_and_run(self, self.tr_, self.power_vm, action)

    def _about(self) -> None:
        QMessageBox.about(
            self, self.tr_("window_main_title"), f"{self.tr_('window_main_title')}\n{self.version}"
        )

    # ---- dialogs --------------------------------------------------------------------------------

    def _show(self, name: str) -> None:
        dlg = self._dialogs.get(name)
        if dlg is None:
            if name == "queue":
                dlg = QueueWidget(self.queue_vm, self.tr_, self)
            elif name == "scan":
                dlg = ScanDialog(
                    self.scan_vm,
                    self.tr_,
                    lambda: self.queue_vm.queueChanged.emit(),
                    self,
                    power_vm=self.power_vm,
                )
            else:
                dlg = SendDialog(self.send_vm, self.tr_, self, power_vm=self.power_vm)
            self._dialogs[name] = dlg
        if name == "send":
            self.send_vm.discover(self.config.get("dldir", "."), self.queue_vm.downloaded)
            self.send_vm.detect_webman() if self.config.get("console_host") else None
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def open_settings(self) -> bool:
        dlg = SettingsDialog(self.settings_vm, self.tr_, self)
        ok = bool(dlg.exec())
        self._update_state()
        return ok

    def show_release(self, check, current: str) -> None:
        ReleaseDialog(check, current, self.tr_, self, getattr(self, "update_vm", None)).exec()

    def check_for_updates(self) -> None:
        """Help menu: manual check; ``update_vm`` is attached by ``create_window``."""
        vm = getattr(self, "update_vm", None)
        if vm is None:
            return
        vm.checked.connect(self._manual_check_done, Qt.ConnectionType.SingleShotConnection)
        vm.check_now()

    def _manual_check_done(self, check) -> None:  # noqa: ANN001
        if check.status == "new":
            self.show_release(check, self.update_vm._checker.version)
            return
        key = {"up_to_date": "window_update_uptodate", "no_asset": "window_update_no_asset"}.get(
            check.status, "window_update_check_failed"
        )
        self.statusBar().showMessage(self.tr_(key), 10000)

    def maybe_warn_keyring(self) -> None:
        if self.settings_vm.keyring_ok or self.config.get("dont_show_again_keyring_support"):
            return
        box = QMessageBox(self)
        box.setWindowTitle(self.tr_("window_keyring_support_title"))
        box.setText(self.tr_("window_keyring_support_info_label", [KEYRING_URL]))
        cb = QCheckBox(self.tr_("window_keyring_support_dont_show_again_label"))
        box.setCheckBox(cb)
        box.addButton(self.tr_("window_keyring_support_ok_btn"), QMessageBox.ButtonRole.AcceptRole)
        web = box.addButton(
            self.tr_("window_keyring_support_browser_btn"), QMessageBox.ButtonRole.ActionRole
        )
        box.exec()
        if box.clickedButton() is web:
            webbrowser.open_new(KEYRING_URL)
        if cb.isChecked() and self._save_config:
            self._save_config({"dont_show_again_keyring_support": True})

    # ---- i18n / lifecycle -----------------------------------------------------------------------

    def retranslate(self) -> None:
        self.texts.apply()
        self.dock.setWindowTitle("Log")
        self._set_title()
        self.patch_model.retranslate()
        for d in self._dialogs.values():
            d.retranslate()  # type: ignore[attr-defined]
        self._results_changed()

    def closeEvent(self, ev) -> None:  # noqa: ANN001
        for vm in (self.main_vm, self.queue_vm, self.scan_vm, self.send_vm, self.power_vm):
            vm.wait()
        for d in self._dialogs.values():
            d.close()
        super().closeEvent(ev)
