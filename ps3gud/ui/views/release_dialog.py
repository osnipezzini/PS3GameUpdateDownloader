"""New-release dialog: open the website or (frozen builds) download and install in place."""

from __future__ import annotations

import webbrowser

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ps3gud.ui.views._tr import Texts


class ReleaseDialog(QDialog):
    def __init__(
        self, check, current: str, tr, parent: QWidget | None = None, update_vm=None
    ) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.check, self.texts, self.update_vm = check, Texts(tr), update_vm
        self.resize(560, 380)
        self.info = QLabel()
        self.head = QLabel()
        self.changelog = QPlainTextEdit(check.changelog)
        self.changelog.setReadOnly(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.status = QLabel()
        self.bar.hide()
        self.status.hide()
        self.web, self.close_btn = QPushButton(), QPushButton()
        self.install_btn = QPushButton()
        self.can_install = bool(update_vm and update_vm.can_self_install and check.download_url)
        self.install_btn.setVisible(self.can_install)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.install_btn)
        row.addWidget(self.web)
        row.addWidget(self.close_btn)
        lay = QVBoxLayout(self)
        for w in (self.info, self.head, self.changelog, self.status, self.bar):
            lay.addWidget(w)
        lay.addLayout(row)
        t = self.texts
        t.bind(self.setWindowTitle, "window_relNotify_title")
        t.bind(self.info.setText, "window_relNotify_version_label", current, check.version)
        t.bind(self.head.setText, "window_relNotify_changelog_label")
        t.bind(self.web.setText, "window_relNotify_web_btn")
        t.bind(self.install_btn.setText, "window_relNotify_dl_btn")
        t.bind(self.close_btn.setText, "window_relNotify_close_btn")
        self.web.clicked.connect(self._open)
        self.close_btn.clicked.connect(self._close)
        self.install_btn.clicked.connect(self._install)
        if update_vm is not None:
            update_vm.progress.connect(self._progress)
            update_vm.statusText.connect(self.status.setText)
            update_vm.installFinished.connect(self._finished)

    def _open(self) -> None:
        if self.check.web_url:
            webbrowser.open_new(self.check.web_url)
        self.accept()

    def _install(self) -> None:
        self.install_btn.setEnabled(False)
        self.web.setEnabled(False)
        self.bar.show()
        self.status.show()
        self.texts.bind(self.close_btn.setText, "window_update_cancel_btn")
        self.update_vm.start(self.check)

    def _progress(self, done, total) -> None:  # noqa: ANN001
        self.bar.setValue(int(done * 100 / total) if total else 0)

    def _finished(self, ok: bool) -> None:
        if ok:
            self.accept()
            return
        self.install_btn.setEnabled(True)
        self.web.setEnabled(True)
        self.bar.hide()
        self.status.hide()
        self.texts.bind(self.close_btn.setText, "window_relNotify_close_btn")

    def _close(self) -> None:
        if self.update_vm is not None and self.update_vm.busy:
            self.update_vm.cancel()
            return
        self.accept()
