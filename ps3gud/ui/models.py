"""Qt item models (read-only tables backed by plain Python lists)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from ps3gud.domain.models import DownloadTask, Patch
from ps3gud.domain.settings import format_size
from ps3gud.ui.viewmodels.scan_vm import STATUS_OK, STATUS_UPDATE, ScanRow


class ListTableModel(QAbstractTableModel):
    """Table model: ``cells(row)`` returns the display strings of one row."""

    def __init__(self, headers: Callable[[], Sequence[str]], parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self._headers = headers
        self._rows: list[Any] = []

    # subclasses override
    def cells(self, row: Any) -> Sequence[str]:
        raise NotImplementedError

    def set_rows(self, rows: Sequence[Any]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def row_at(self, index: int) -> Any:
        return self._rows[index]

    def retranslate(self) -> None:
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, self.columnCount() - 1)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._headers())

    def headerData(
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self._headers()[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self.cells(self._rows[index.row()])[index.column()]
        return None


class PatchModel(ListTableModel):
    """Search results: Title ID | Version | Filesize | PS3 FW Version."""

    def cells(self, p: Patch) -> Sequence[str]:
        return [p.title_id, p.version, format_size(p.size), p.ps3_system_ver]


class QueueModel(ListTableModel):
    """Download queue: Num | Game | TitleID | Version | Filesize | Status."""

    def __init__(self, headers, status: Callable[[str], str], parent=None) -> None:  # noqa: ANN001
        super().__init__(headers, parent)
        self._status = status

    def cells(self, row: tuple[int, DownloadTask]) -> Sequence[str]:
        n, t = row
        return [
            str(n),
            t.title,
            t.title_id,
            t.patch.version,
            format_size(t.size),
            self._status(t.code),
        ]

    def set_tasks(self, tasks: Sequence[DownloadTask]) -> None:
        self.set_rows(list(enumerate(tasks, 1)))

    def task_at(self, index: int) -> DownloadTask:
        return self.row_at(index)[1]

    def refresh_status(self, code: str) -> None:
        for i, (_n, t) in enumerate(self._rows):
            if t.code == code:
                self.dataChanged.emit(self.index(i, 5), self.index(i, 5))
                return


class ScanModel(ListTableModel):
    """Scan results: Title | Title ID | Source | Installed | Latest | Status."""

    def __init__(self, headers, status_text: Callable[[ScanRow], str], parent=None) -> None:  # noqa: ANN001
        super().__init__(headers, parent)
        self._status_text = status_text

    def cells(self, r: ScanRow) -> Sequence[str]:
        return [
            r.game.title,
            r.game.title_id,
            r.game.source,
            r.game.installed_version or "-",
            r.latest or "-",
            self._status_text(r),
        ]

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.ForegroundRole and index.isValid():
            from PySide6.QtGui import QBrush, QColor

            status = self._rows[index.row()].status
            if status == STATUS_UPDATE:
                return QBrush(QColor("#d98a00"))
            if status == STATUS_OK:
                return QBrush(QColor("#2e9b4f"))
        return super().data(index, role)


class UploadModel(ListTableModel):
    """Upload list: File | Size | Progress | Status."""

    def __init__(self, headers, parent=None) -> None:  # noqa: ANN001
        super().__init__(headers, parent)
        self.progress: dict[Path, int] = {}
        self.state: dict[Path, str] = {}

    def cells(self, p: Path) -> Sequence[str]:
        try:
            size = format_size(p.stat().st_size)
        except OSError:
            size = "?"
        pct = self.progress.get(p)
        return [p.name, size, "" if pct is None else f"{pct}%", self.state.get(p, "")]

    def set_files(self, files: Sequence[Path]) -> None:
        self.progress.clear()
        self.state.clear()
        self.set_rows(files)

    def update_file(self, path: Path, *, pct: int | None = None, state: str | None = None) -> None:
        if pct is not None:
            self.progress[path] = pct
        if state is not None:
            self.state[path] = state
        if path in self._rows:
            i = self._rows.index(path)
            self.dataChanged.emit(self.index(i, 2), self.index(i, 3))
