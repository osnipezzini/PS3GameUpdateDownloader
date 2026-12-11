"""Qt entry point: builds the core context, wires view models and shows the window."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ps3gud.adapters.ps3_ftp import Ps3Ftp
from ps3gud.adapters.webman_http import WebmanHttp
from ps3gud.app_context import PROJECT_ROOT, AppContext, build_context
from ps3gud.ui.viewmodels.main_vm import MainViewModel
from ps3gud.ui.viewmodels.power_vm import PowerViewModel
from ps3gud.ui.viewmodels.queue_vm import QueueViewModel
from ps3gud.ui.viewmodels.scan_vm import ScanViewModel
from ps3gud.ui.viewmodels.send_vm import SendViewModel
from ps3gud.ui.viewmodels.settings_vm import SettingsViewModel, keyring_available
from ps3gud.ui.views.main_window import MainWindow
from ps3gud.ui.workers import QtLogHandler


def create_window(ctx: AppContext, log_handler: QtLogHandler | None = None) -> MainWindow:
    """Wire view models to the core. Separated from ``main`` so tests can reuse it."""
    keyring_ok = keyring_available()
    if not keyring_ok:
        ctx.config["use_proxy"] = False
    tr = ctx.loc

    queue_vm = QueueViewModel(ctx.queue, tr=tr)

    def add_to_queue(patch, title) -> bool:  # noqa: ANN001
        return queue_vm.add(patch, title)

    def persist(values: dict[str, Any]) -> None:
        ctx.save_config(values)

    def scanner_factory(conn: dict[str, Any], emit, cancel):  # noqa: ANN001, ANN202
        fs = Ps3Ftp(
            conn["console_host"], conn["console_port"], conn["console_user"], conn["console_pass"]
        )
        return ctx.make_console_scanner(fs=fs, progress_cb=emit, cancel=cancel)

    def sender_factory(install: bool):  # noqa: ANN202
        ctx.config["console_webman_install"] = install
        return ctx.make_sender()

    def probe_webman() -> bool:
        host = ctx.config.get("console_host", "")
        return bool(host) and WebmanHttp(host).detect()

    main_vm = MainViewModel(
        ctx.check_updates,
        add_to_queue,
        ctx.config,
        tr=tr,
        rpcs3_source_factory=lambda path: ctx.make_rpcs3_source(path),
        release_checker=ctx.release_checker,
        titledb=ctx.titledb,
    )
    scan_vm = ScanViewModel(
        scanner_factory, ctx.check_updates, add_to_queue, ctx.config, persist, tr=tr
    )
    send_vm = SendViewModel(sender_factory, probe_webman, ctx.config, tr=tr)
    power_vm = PowerViewModel(lambda host: ctx.make_power(host), ctx.config, tr=tr)
    settings_vm = SettingsViewModel(
        ctx.config, persist, ctx.loc.set_language, ctx.loc.languages, keyring_ok=keyring_ok, tr=tr
    )

    version, commit = "", ""
    if ctx.release_checker is not None:
        version, commit = ctx.release_checker.version, ctx.release_checker.commit_id
    win = MainWindow(
        tr=tr,
        main_vm=main_vm,
        queue_vm=queue_vm,
        scan_vm=scan_vm,
        send_vm=send_vm,
        power_vm=power_vm,
        settings_vm=settings_vm,
        config=ctx.config,
        save_config=persist,
        version=f"{version} (Git: {commit})" if version else "",
        log_handler=log_handler,
    )
    if ctx.release_checker is not None:
        import tempfile

        import requests

        from ps3gud.domain.settings import proxies_from_config
        from ps3gud.ui.viewmodels.update_vm import UpdateViewModel
        from ps3gud.usecases.self_update import SelfUpdate

        def fetch_text(url: str) -> str:
            resp = requests.get(url, proxies=proxies_from_config(ctx.config), timeout=30)
            resp.raise_for_status()
            return resp.text

        updater = SelfUpdate(ctx.downloader, fetch_text, Path(tempfile.gettempdir()) / "PS3GUD")
        win.update_vm = UpdateViewModel(ctx.release_checker, updater, tr=tr, parent=win)
        win.update_vm.readyToQuit.connect(QApplication.quit)
        win.update_vm.message.connect(lambda s: win.statusBar().showMessage(s, 10000))
        win.update_vm.error.connect(lambda s: win.statusBar().showMessage(s, 15000))
    return win


def main(argv: list[str] | None = None) -> int:
    handler = QtLogHandler(logging.INFO)
    root = logging.getLogger("ps3gud")
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    logging.basicConfig(level=logging.INFO)

    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("PS3GameUpdateDownloader")
    icon = PROJECT_ROOT / "images" / "icon_16x16.png"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))

    ctx = build_context()
    win = create_window(ctx, handler)
    win.show()
    log = logging.getLogger("ps3gud.ui")
    log.info("PS3GameUpdateDownloader %s", win.version)
    log.info(ctx.loc("msg_sonyPS3StoreShutdownNotice"))

    def startup() -> None:
        win.maybe_warn_keyring()
        win.main_vm.refresh_titledb()
        win.main_vm.check_release()

    QTimer.singleShot(0, startup)
    try:
        return app.exec()
    finally:
        root.removeHandler(handler)


if __name__ == "__main__":
    sys.exit(main())
