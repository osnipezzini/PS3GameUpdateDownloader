"""Shared confirmation flow for the console power buttons."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from ps3gud.ui.viewmodels.power_vm import PowerViewModel


def confirm_and_run(
    parent: QWidget,
    tr,
    vm: PowerViewModel,
    action: str,
    host: str | None = None,  # noqa: ANN001
) -> bool:
    """Ask for confirmation, then send ``action`` off the GUI thread."""
    host = (host or vm.host()).strip()
    if not host:
        vm.fail(vm.t("window_console_nohost"))
        return False
    answer = QMessageBox.question(
        parent,
        tr("window_console_menu"),
        tr(f"window_console_confirm_{action}", [host]),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False
    return vm.run(action, host)


def notify_sent(parent: QWidget, tr, action: str) -> None:  # noqa: ANN001
    text = tr(f"window_console_sent_{action}")
    if action != "shutdown":
        text += "\n\n" + tr("window_console_hen_note")
    QMessageBox.information(parent, tr("window_console_menu"), text)
