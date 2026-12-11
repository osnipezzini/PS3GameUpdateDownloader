"""Scan a PS3 over FTP and queue the missing patches."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ps3gud.domain.settings import percent
from ps3gud.ui.models import ScanModel
from ps3gud.ui.viewmodels.power_vm import PowerViewModel
from ps3gud.ui.viewmodels.scan_vm import STATUS_OK, STATUS_UPDATE, ScanRow, ScanViewModel
from ps3gud.ui.views._tr import Texts
from ps3gud.ui.views.power_ui import confirm_and_run


class ScanDialog(QDialog):
    def __init__(
        self,
        vm: ScanViewModel,
        tr,
        on_queue_changed=None,
        parent: QWidget | None = None,  # noqa: ANN001
        power_vm: PowerViewModel | None = None,
    ) -> None:
        super().__init__(parent)
        self.vm, self.texts, self._tr = vm, Texts(tr), tr
        self.power_vm = power_vm
        self._on_queue_changed = on_queue_changed
        self.resize(820, 520)
        d = vm.connection_defaults()
        self.host = QLineEdit(d["console_host"])
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(d["console_port"])
        self.user = QLineEdit(d["console_user"])
        self.password = QLineEdit(d["console_pass"])
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.labels = [QLabel() for _ in range(4)]
        form = QFormLayout()
        for lab, w in zip(
            self.labels, (self.host, self.port, self.user, self.password), strict=True
        ):
            form.addRow(lab, w)

        self.scan_btn, self.cancel_btn = QPushButton(), QPushButton()
        self.add_btn, self.close_btn = QPushButton(), QPushButton()
        self.model = ScanModel(
            lambda: [
                tr(k)
                for k in (
                    "window_scan_col_title",
                    "window_scan_col_titleid",
                    "window_scan_col_source",
                    "window_scan_col_installed",
                    "window_scan_col_latest",
                    "window_scan_col_status",
                )
            ],
            self._status_text,
            self,
        )
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSortingEnabled(False)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.status = QLabel()
        self.orphans = QCheckBox()
        self.orphans.setChecked(vm.show_orphans)

        top = QHBoxLayout()
        top.addWidget(self.scan_btn)
        top.addWidget(self.cancel_btn)
        top.addStretch()
        self.restart_btn, self.hard_btn, self.shutdown_btn = (
            QPushButton(),
            QPushButton(),
            QPushButton(),
        )
        for b in (self.restart_btn, self.hard_btn, self.shutdown_btn):
            top.addWidget(b)
        bottom = QHBoxLayout()
        bottom.addWidget(self.add_btn)
        bottom.addStretch()
        bottom.addWidget(self.close_btn)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(top)
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addWidget(self.orphans)
        lay.addWidget(self.table)
        lay.addLayout(bottom)

        t = self.texts
        t.bind(self.setWindowTitle, "window_scan_title")
        for lab, key in zip(self.labels, ("host", "port", "user", "pass"), strict=True):
            t.bind(lab.setText, f"window_scan_{key}_label")
        t.bind(self.scan_btn.setText, "window_scan_scan_btn")
        t.bind(self.cancel_btn.setText, "window_scan_cancel_btn")
        t.bind(self.restart_btn.setText, "window_console_restart")
        t.bind(self.hard_btn.setText, "window_console_hard")
        t.bind(self.shutdown_btn.setText, "window_console_shutdown")
        t.bind(self.add_btn.setText, "window_scan_add_btn")
        t.bind(self.close_btn.setText, "window_scan_close_btn")
        t.bind(self.orphans.setText, "window_scan_show_orphans")

        self.scan_btn.clicked.connect(self._scan)
        self.cancel_btn.clicked.connect(vm.cancel)
        self.add_btn.clicked.connect(self._add)
        for b, action in (
            (self.restart_btn, "restart"),
            (self.hard_btn, "hard"),
            (self.shutdown_btn, "shutdown"),
        ):
            b.clicked.connect(lambda _c=False, a=action: self._power(a))
        self.host.textChanged.connect(self._update_buttons)
        if power_vm is not None:
            power_vm.busyChanged.connect(self._update_buttons)
        self.orphans.toggled.connect(vm.set_show_orphans)
        self.close_btn.clicked.connect(self.close)
        vm.rowsChanged.connect(self._rows_changed)
        vm.progress.connect(self._progress)
        vm.busyChanged.connect(self._update_buttons)
        vm.message.connect(self.status.setText)
        vm.error.connect(self.status.setText)
        self._update_buttons()

    def _status_text(self, r: ScanRow) -> str:
        if r.status == STATUS_UPDATE:
            return self._tr("window_scan_status_update", [", ".join(p.version for p in r.patches)])
        return self._tr(
            "window_scan_status_ok" if r.status == STATUS_OK else "window_scan_status_unknown"
        )

    def _scan(self) -> None:
        self.vm.scan(self.host.text(), self.port.value(), self.user.text(), self.password.text())

    def _power(self, action: str) -> None:
        if self.power_vm is not None:
            confirm_and_run(self, self._tr, self.power_vm, action, self.host.text())

    def _add(self) -> None:
        self.vm.add_missing_to_queue()
        if self._on_queue_changed:
            self._on_queue_changed()

    def _rows_changed(self) -> None:
        self.model.set_rows(self.vm.visible_rows)
        self._update_buttons()

    def _progress(self, text: str, done: object, total: object) -> None:
        self.status.setText(text)
        self.bar.setRange(0, 100)
        self.bar.setValue(percent(int(done), int(total)))

    def _update_buttons(self, *_: object) -> None:
        busy = self.vm.busy
        self.scan_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        self.add_btn.setEnabled(not busy and bool(self.vm.missing_patches()))
        power_ok = (
            self.power_vm is not None
            and not self.power_vm.busy
            and bool(self.host.text().strip())
            and not busy
        )
        for b in (self.restart_btn, self.hard_btn, self.shutdown_btn):
            b.setEnabled(power_ok)
        for w in (self.host, self.port, self.user, self.password):
            w.setEnabled(not busy)
        if not busy:
            self.bar.setValue(0)

    def closeEvent(self, ev) -> None:  # noqa: ANN001
        self.vm.cancel()
        super().closeEvent(ev)

    def retranslate(self) -> None:
        self.texts.apply()
        self.model.retranslate()
        self._rows_changed()
