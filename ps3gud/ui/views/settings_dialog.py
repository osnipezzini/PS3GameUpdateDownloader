"""Configuration dialog (all legacy options + proxy + console/RPCS3)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ps3gud.ui.viewmodels.settings_vm import SettingsViewModel
from ps3gud.ui.views._tr import Texts

KEYRING_URL = "https://github.com/jaraco/keyring"


class SettingsDialog(QDialog):
    def __init__(self, vm: SettingsViewModel, tr, parent: QWidget | None = None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.vm, self.texts = vm, Texts(tr)
        self.setModal(True)
        self.resize(560, 0)
        v = vm.values()

        self.dldir = QLineEdit(str(v["dldir"] or ""))
        browse = QPushButton("...")
        browse.setMaximumWidth(40)
        browse.clicked.connect(self._browse_dir)
        dl_row = QHBoxLayout()
        dl_row.addWidget(self.dldir)
        dl_row.addWidget(browse)

        self.verify = QCheckBox()
        self.verify.setChecked(bool(v["verify"]))
        self.check_dl = QCheckBox()
        self.check_dl.setChecked(bool(v["checkIfAlreadyDownloaded"]))
        self.check_rel = QCheckBox()
        self.check_rel.setChecked(bool(v["checkForNewRelease"]))
        self.threshold = QSpinBox()
        self.threshold.setRange(0, 100000)
        self.threshold.setValue(int(v["storageThresholdNew"] or 0))
        self.lang = QComboBox()
        for lang in vm.languages:
            self.lang.addItem(lang["language_name"], lang["language_short"])
        self.lang.setCurrentIndex(max(0, self.lang.findData(v["currentLoc"])))
        self.rename = QCheckBox()
        self.rename.setChecked(bool(v["rename_pkgs"]))
        self.add_all = QCheckBox()
        self.add_all.setChecked(bool(v["add_all_updates_to_queue_automatically"]))
        self.bypass = QCheckBox()
        self.bypass.setChecked(bool(v["bypass_ssl"]))
        self.upd_db = QCheckBox()
        self.upd_db.setChecked(bool(v["update_titledb"]))

        self.form = QFormLayout()
        self.labels: dict[str, QLabel] = {}

        def row(key: str, widget, tip: str | None = None, form=None) -> None:  # noqa: ANN001
            lab = QLabel()
            self.labels[key] = lab
            self.texts.bind(lab.setText, key)
            if tip:
                self.texts.bind(lab.setToolTip, tip)
                if hasattr(widget, "setToolTip"):
                    self.texts.bind(widget.setToolTip, tip)
            (form or self.form).addRow(lab, widget)

        row("window_config_dldir_label", dl_row)
        row("window_config_verify_label", self.verify)
        row("window_config_checkIfAlreadyDownloaded_label", self.check_dl)
        row("window_config_checkForNewRelease_label", self.check_rel)
        row("window_config_storageThreshold_label", self.threshold)
        row("window_config_currentLoc_label", self.lang)
        row("window_config_renamepkgs_label", self.rename, "window_config_renamepkgs_tooltip")
        row(
            "window_config_add_all_updates_to_queue_automatically_label",
            self.add_all,
            "window_config_add_all_updates_to_queue_automatically_tooltip",
        )
        row("window_config_bypass_ssl_label", self.bypass, "window_config_bypass_ssl_tooltip")
        row("window_config_updatetitledb_label", self.upd_db)

        # proxy
        self.use_proxy = QCheckBox()
        self.use_proxy.setChecked(bool(v["use_proxy"]) and vm.keyring_ok)
        self.proxy_ip = QLineEdit(str(v["proxy_ip"] or ""))
        self.proxy_port = QLineEdit(str(v["proxy_port"] or ""))
        self.proxy_user = QLineEdit(v["proxy_user"] or "")
        self.proxy_pass = QLineEdit(v["proxy_pass"] or "")
        self.proxy_pass.setEchoMode(QLineEdit.EchoMode.Password)
        proxy_form = QFormLayout()
        row("window_config_useproxy_label", self.use_proxy, form=proxy_form)
        row("window_config_proxyip_label", self.proxy_ip, form=proxy_form)
        row("window_config_proxyport_label", self.proxy_port, form=proxy_form)
        row("window_config_proxyuser_laber", self.proxy_user, form=proxy_form)
        row("window_config_proxypass_label", self.proxy_pass, form=proxy_form)
        self.proxy_box = QGroupBox("SOCKS5")
        pl = QVBoxLayout(self.proxy_box)
        if not vm.keyring_ok:
            warn = QLabel()
            warn.setWordWrap(True)
            self.texts.bind(warn.setText, "window_keyring_support_info_label", KEYRING_URL)
            pl.addWidget(warn)
        pl.addLayout(proxy_form)
        proxy_widgets = (
            self.use_proxy,
            self.proxy_ip,
            self.proxy_port,
            self.proxy_user,
            self.proxy_pass,
        )
        if not vm.keyring_ok:
            for w in proxy_widgets:
                w.setEnabled(False)
        else:
            self.use_proxy.toggled.connect(
                lambda on: [w.setEnabled(on) for w in proxy_widgets[1:]]
            )
            for w in proxy_widgets[1:]:
                w.setEnabled(self.use_proxy.isChecked())

        # console + rpcs3
        self.c_host = QLineEdit(str(v["console_host"] or ""))
        self.c_port = QSpinBox()
        self.c_port.setRange(1, 65535)
        self.c_port.setValue(int(v["console_port"] or 21))
        self.c_user = QLineEdit(str(v["console_user"] or ""))
        self.c_pass = QLineEdit(str(v["console_pass"] or ""))
        self.c_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.c_webman = QCheckBox()
        self.c_webman.setChecked(bool(v["console_webman_install"]))
        self.rpcs3 = QLineEdit(str(v["rpcs3_games_yml"] or ""))
        rp_btn = QPushButton("...")
        rp_btn.setMaximumWidth(40)
        rp_btn.clicked.connect(self._browse_yml)
        rp_row = QHBoxLayout()
        rp_row.addWidget(self.rpcs3)
        rp_row.addWidget(rp_btn)
        con_form = QFormLayout()
        row("window_scan_host_label", self.c_host, form=con_form)
        row("window_scan_port_label", self.c_port, form=con_form)
        row("window_scan_user_label", self.c_user, form=con_form)
        row("window_scan_pass_label", self.c_pass, form=con_form)
        row("window_send_webman_check", self.c_webman, form=con_form)
        row("window_rpcs3import_label", rp_row, form=con_form)
        self.console_box = QGroupBox()
        self.texts.bind(self.console_box.setTitle, "window_scan_section")
        self.console_box.setLayout(con_form)

        self.buttons = QDialogButtonBox()
        self.save_btn = QPushButton()
        self.cancel_btn = QPushButton()
        self.buttons.addButton(self.save_btn, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(self.cancel_btn, QDialogButtonBox.ButtonRole.RejectRole)
        self.texts.bind(self.save_btn.setText, "window_config_save_btn")
        self.texts.bind(self.cancel_btn.setText, "window_config_cancel_btn")
        self.texts.bind(self.setWindowTitle, "window_config_title")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(self.form)
        lay.addWidget(self.proxy_box)
        lay.addWidget(self.console_box)
        lay.addWidget(self.buttons)

    def _browse_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "", self.dldir.text())
        if d:
            self.dldir.setText(d)

    def _browse_yml(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "", self.rpcs3.text(), "games.yml (games.yml);;*")
        if f:
            self.rpcs3.setText(f)

    def collect(self) -> dict:
        return {
            "dldir": self.dldir.text(),
            "verify": self.verify.isChecked(),
            "checkIfAlreadyDownloaded": self.check_dl.isChecked(),
            "checkForNewRelease": self.check_rel.isChecked(),
            "storageThresholdNew": self.threshold.value(),
            "currentLoc": self.lang.currentData(),
            "rename_pkgs": self.rename.isChecked(),
            "add_all_updates_to_queue_automatically": self.add_all.isChecked(),
            "bypass_ssl": self.bypass.isChecked(),
            "update_titledb": self.upd_db.isChecked(),
            "use_proxy": self.use_proxy.isChecked(),
            "proxy_ip": self.proxy_ip.text(),
            "proxy_port": self.proxy_port.text(),
            "proxy_user": self.proxy_user.text() if self.use_proxy.isChecked() else None,
            "proxy_pass": self.proxy_pass.text() if self.use_proxy.isChecked() else None,
            "console_host": self.c_host.text().strip(),
            "console_port": self.c_port.value(),
            "console_user": self.c_user.text(),
            "console_pass": self.c_pass.text(),
            "console_webman_install": self.c_webman.isChecked(),
            "rpcs3_games_yml": self.rpcs3.text().strip(),
        }

    def _save(self) -> None:
        if self.vm.apply(self.collect()):
            self.accept()
