"""Download queue window."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ps3gud.domain.settings import format_size, percent
from ps3gud.ui.models import QueueModel
from ps3gud.ui.viewmodels.queue_vm import QueueViewModel
from ps3gud.ui.views._tr import Texts


class QueueWidget(QDialog):
    def __init__(self, vm: QueueViewModel, tr, parent: QWidget | None = None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.vm, self.texts = vm, Texts(tr)
        self.resize(720, 420)
        self.model = QueueModel(
            lambda: (
                [
                    tr(k)
                    for k in (
                        "window_queue_table_num",
                        "window_queue_table_game",
                        "window_queue_table_titleid",
                        "window_queue_table_ver",
                        "window_queue_table_size",
                    )
                ]
                + ["%"]
            ),
            lambda code: vm.status.get(code, ""),
            self,
        )
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()

        self.total = QLabel()
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.speed = QLabel()
        self.up, self.down, self.remove = QPushButton(), QPushButton(), QPushButton()
        self.export_btn, self.start, self.cancel, self.close_btn = (
            QPushButton(),
            QPushButton(),
            QPushButton(),
            QPushButton(),
        )
        row = QHBoxLayout()
        for b in (self.up, self.down, self.remove, self.export_btn):
            row.addWidget(b)
        row.addStretch()
        for b in (self.start, self.cancel, self.close_btn):
            row.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addWidget(self.total)
        lay.addWidget(self.bar)
        lay.addWidget(self.speed)
        lay.addLayout(row)

        t = self.texts
        t.bind(self.setWindowTitle, "window_queue_title")
        t.bind(self.up.setText, "window_queue_moveup_btn")
        t.bind(self.down.setText, "window_queue_movedown_btn")
        t.bind(self.remove.setText, "window_queue_remove_btn")
        t.bind(self.export_btn.setText, "window_queue_export_btn")
        t.bind(self.start.setText, "window_queue_download_btn")
        t.bind(self.cancel.setText, "window_select_cancel_btn")
        t.bind(self.close_btn.setText, "window_queue_close_btn")

        self.up.clicked.connect(lambda: self._act(vm.move_up, keep=-1))
        self.down.clicked.connect(lambda: self._act(vm.move_down, keep=1))
        self.remove.clicked.connect(lambda: self._act(vm.remove))
        self.export_btn.clicked.connect(self._export)
        self.start.clicked.connect(vm.start)
        self.cancel.clicked.connect(vm.cancel)
        self.close_btn.clicked.connect(self.close)
        vm.queueChanged.connect(self.refresh)
        vm.busyChanged.connect(self._update_buttons)
        vm.taskStatus.connect(self.model.refresh_status)
        vm.taskProgress.connect(self._on_progress)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_buttons())
        self.refresh()

    # ---- helpers ------------------------------------------------------------------

    def _selected_code(self) -> str | None:
        rows = self.table.selectionModel().selectedRows()
        return self.model.task_at(rows[0].row()).code if rows else None

    def _act(self, fn, keep: int = 0) -> None:  # noqa: ANN001
        code = self._selected_code()
        if code is None:
            return
        row = self.table.selectionModel().selectedRows()[0].row()
        fn(code)
        if keep:
            self.table.selectRow(max(0, min(self.model.rowCount() - 1, row + keep)))

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, self.texts.tr("window_queue_export_label"), "queue.txt"
        )
        if path:
            self.vm.export(path)

    def _on_progress(self, code: str, done: object, total: object, speed: float) -> None:
        pct = percent(int(done), int(total))
        self.bar.setValue(pct)
        self.speed.setText(
            f"{code}: {format_size(done)}/{format_size(total)} ({pct}%) - {format_size(speed)}/s"
        )
        self.model.refresh_status(code)
        self.vm.status[code] = f"{pct}%"

    def refresh(self) -> None:
        self.model.set_tasks(self.vm.tasks)
        self.total.setText(
            self.texts.tr("window_queue_totalsize_label", [format_size(self.vm.total_size())])
        )
        self._update_buttons()

    def _update_buttons(self, *_: object) -> None:
        busy, has = self.vm.busy, self.model.rowCount() > 0
        sel = self._selected_code() is not None
        for b in (self.up, self.down, self.remove):
            b.setEnabled(sel and not busy)
        self.start.setEnabled(has and not busy)
        self.export_btn.setEnabled(has)
        self.cancel.setEnabled(busy)
        if not busy:
            self.bar.setValue(0)
            self.speed.clear()

    def retranslate(self) -> None:
        self.texts.apply()
        self.model.retranslate()
        self.refresh()
