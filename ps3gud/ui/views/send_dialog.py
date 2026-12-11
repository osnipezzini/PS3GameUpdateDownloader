"""Upload downloaded PKGs to the PS3."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ps3gud.domain.settings import percent
from ps3gud.ui.models import UploadModel
from ps3gud.ui.viewmodels.power_vm import PowerViewModel
from ps3gud.ui.viewmodels.send_vm import SendViewModel
from ps3gud.ui.views._tr import Texts
from ps3gud.ui.views.power_ui import confirm_and_run


class SendDialog(QDialog):
    def __init__(
        self,
        vm: SendViewModel,
        tr,
        parent: QWidget | None = None,  # noqa: ANN001
        power_vm: PowerViewModel | None = None,
    ) -> None:
        super().__init__(parent)
        self.vm, self.texts, self._tr, self.power_vm = vm, Texts(tr), tr, power_vm
        self.resize(700, 420)
        self.model = UploadModel(
            lambda: [
                tr(k)
                for k in (
                    "window_send_col_file",
                    "window_send_col_size",
                    "window_send_col_progress",
                    "window_send_col_status",
                )
            ],
            self,
        )
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.empty = QLabel()
        self.webman = QCheckBox()
        self.webman.setEnabled(False)
        self.delete_pkg = QCheckBox()
        self.delete_pkg.setChecked(bool(vm.config.get("console_webman_delete_pkg", False)))
        self.delete_pkg.setEnabled(False)
        self.install_warning = QLabel()
        self.install_warning.setWordWrap(True)
        self.install_warning.hide()
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.restart_note = QLabel()
        self.restart_note.setWordWrap(True)
        self.restart_note.hide()
        self.restart_btn = QPushButton()
        self.restart_btn.hide()
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.add_btn, self.send_btn = QPushButton(), QPushButton()
        self.cancel_btn, self.close_btn = QPushButton(), QPushButton()
        row = QHBoxLayout()
        row.addWidget(self.add_btn)
        row.addStretch()
        for b in (self.send_btn, self.cancel_btn, self.close_btn):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addWidget(self.empty)
        lay.addWidget(self.webman)
        lay.addWidget(self.install_warning)
        lay.addWidget(self.delete_pkg)
        lay.addWidget(self.note)
        lay.addWidget(self.restart_note)
        lay.addWidget(self.restart_btn)
        lay.addWidget(self.bar)
        lay.addLayout(row)

        t = self.texts
        t.bind(self.setWindowTitle, "window_send_title")
        t.bind(self.add_btn.setText, "window_send_add_files_btn")
        t.bind(self.send_btn.setText, "window_send_start_btn")
        t.bind(self.cancel_btn.setText, "window_send_cancel_btn")
        t.bind(self.close_btn.setText, "window_send_close_btn")
        t.bind(self.delete_pkg.setText, "window_send_delete_check")
        t.bind(self.note.setText, "window_send_cancel_note")
        t.bind(self.restart_note.setText, "window_send_restart_suggest")
        t.bind(self.restart_btn.setText, "window_console_restart")
        t.bind(self.install_warning.setText, "window_send_install_risk_label")
        self._set_webman_text()

        self.add_btn.clicked.connect(self._add_files)
        self.send_btn.clicked.connect(self._send)
        self.cancel_btn.clicked.connect(vm.cancel)
        self.close_btn.clicked.connect(self.close)
        vm.filesChanged.connect(self._files_changed)
        vm.fileProgress.connect(self._progress)
        vm.fileResult.connect(self._result)
        vm.fileState.connect(self._state)
        vm.restartSuggested.connect(self._suggest_restart)
        vm.stillInstalling.connect(self._ask_still_installing)
        vm.stillInstallingClosed.connect(self._close_prompt)
        self._prompt: QMessageBox | None = None
        self.restart_btn.clicked.connect(self._restart)
        self.webman.toggled.connect(self._update_buttons)
        self.webman.clicked.connect(self._confirm_install)
        vm.webmanDetected.connect(self._webman_detected)
        vm.busyChanged.connect(self._update_buttons)
        self._files_changed()

    def _set_webman_text(self) -> None:
        text = self.texts.tr("window_send_webman_check")
        if not self.vm.webman:
            text += " " + self.texts.tr("window_send_webman_missing")
        self.webman.setText(text)

    def _confirm_install(self, checked: bool) -> None:
        """Enabling webMAN install needs an explicit Yes; No (or closing) keeps it off."""
        if not checked:
            return
        answer = QMessageBox.warning(
            self,
            self.texts.tr("window_send_install_risk_title"),
            self.texts.tr("window_send_install_risk_text"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.webman.setChecked(False)

    def _webman_detected(self, found: bool) -> None:
        self.webman.setEnabled(found and not self.vm.busy)
        if not found:
            self.webman.setChecked(False)
        self._set_webman_text()

    def _files_changed(self) -> None:
        self.model.set_files(self.vm.files)
        self.empty.setText("" if self.vm.files else self.texts.tr("window_send_nofiles"))
        self._update_buttons()

    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "", "", "PKG (*.pkg);;*")
        if paths:
            self.vm.add_files(paths)

    def _state(self, path: Path, _state: str, text: str) -> None:
        self.model.update_file(path, state=text)

    def _ask_still_installing(self, path: Path) -> None:
        """Non-blocking prompt; closing it (or no answer) keeps waiting."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.texts.tr("window_send_still_title"))
        box.setText(self.texts.tr("window_send_still_text").format(path.name))
        keep = box.addButton(
            self.texts.tr("window_send_still_keep"), QMessageBox.ButtonRole.AcceptRole
        )
        stop = box.addButton(
            self.texts.tr("window_send_still_stop"), QMessageBox.ButtonRole.RejectRole
        )
        box.setDefaultButton(keep)
        box.finished.connect(
            lambda _r: self.vm.answer_still_installing(box.clickedButton() is not stop)
        )
        self._prompt = box
        box.open()

    def _close_prompt(self) -> None:
        if self._prompt is not None:
            self._prompt.close()
            self._prompt = None

    def _suggest_restart(self) -> None:
        self.restart_note.show()
        self.restart_btn.setVisible(self.power_vm is not None)

    def _restart(self) -> None:
        if self.power_vm is not None:
            confirm_and_run(self, self._tr, self.power_vm, "restart")

    def _send(self) -> None:
        rows = sorted(i.row() for i in self.table.selectionModel().selectedRows())
        files = [self.model.row_at(r) for r in rows] or None
        for p in files or self.vm.files:
            self.model.update_file(p, pct=0, state="")
        self.restart_note.hide()
        self.restart_btn.hide()
        self.vm.start(files, self.webman.isChecked(), self.delete_pkg.isChecked())

    def _progress(self, path: Path, done: object, total: object) -> None:
        pct = percent(int(done), int(total))
        self.model.update_file(path, pct=pct)
        self.bar.setValue(pct)

    def _result(self, path: Path, ok: bool, text: str) -> None:
        self.model.update_file(path, pct=100 if ok else None, state=text)

    def _update_buttons(self, *_: object) -> None:
        busy = self.vm.busy
        self.send_btn.setEnabled(not busy and bool(self.vm.files))
        self.add_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        self.webman.setEnabled(self.vm.webman and not busy)
        self.install_warning.setVisible(self.webman.isChecked())
        self.delete_pkg.setEnabled(self.vm.webman and not busy and self.webman.isChecked())
        self.restart_btn.setEnabled(self.power_vm is not None and self.power_vm.available)
        if not busy:
            self.bar.setValue(0)

    def closeEvent(self, ev) -> None:  # noqa: ANN001
        self.vm.cancel()
        super().closeEvent(ev)

    def retranslate(self) -> None:
        self.texts.apply()
        self._set_webman_text()
        self.model.retranslate()
        self.empty.setText("" if self.vm.files else self.texts.tr("window_send_nofiles"))
