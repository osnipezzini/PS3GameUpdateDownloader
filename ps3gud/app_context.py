"""Composition root: wires the default adapters into the use cases."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ps3gud.adapters.config_json import JsonConfigStore
from ps3gud.adapters.github_release import GithubReleaseChecker
from ps3gud.adapters.http_downloader import HttpDownloader
from ps3gud.adapters.keyring_store import KeyringCredentialStore
from ps3gud.adapters.ps3_ftp import Ps3Ftp
from ps3gud.adapters.rpcs3 import Rpcs3GameSource
from ps3gud.adapters.sony import SonyUpdateSource
from ps3gud.adapters.titledb_json import JsonTitleDB
from ps3gud.adapters.webman_http import WebmanHttp
from ps3gud.domain.settings import proxies_from_config
from ps3gud.i18n import Loc
from ps3gud.ports.protocols import (
    ConfigStore,
    ConsoleFS,
    CredentialStore,
    Downloader,
    TitleDB,
    UpdateSource,
)
from ps3gud.usecases.check_updates import CheckUpdates
from ps3gud.usecases.console_power import ConsolePowerControl
from ps3gud.usecases.download_queue import DownloadQueue
from ps3gud.usecases.scan_console import ScanConsole
from ps3gud.usecases.send_to_console import SendToConsole

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class AppContext:
    """Everything the UI needs. ``config`` is the live, mutable settings dict."""

    config: dict[str, Any]
    config_store: ConfigStore
    credentials: CredentialStore
    loc: Loc
    titledb: TitleDB
    update_source: UpdateSource
    downloader: Downloader
    check_updates: CheckUpdates
    queue: DownloadQueue
    release_checker: GithubReleaseChecker | None

    # ---- settings ---------------------------------------------------------------

    def proxies(self) -> dict[str, str]:
        return proxies_from_config(self.config)

    def save_config(self, new_config: dict[str, Any] | None = None) -> None:
        """Persist ``new_config`` (or the current one). Proxy credentials go to the keyring."""
        if new_config is not None:
            user, pwd = new_config.get("proxy_user"), new_config.get("proxy_pass")
            if new_config.get("use_proxy") and user is not None and pwd is not None:
                self.credentials.set_proxy_credentials(user, pwd)
            self.config.update(new_config)
        self.config_store.save(self.config)

    # ---- console ------------------------------------------------------------------

    def make_console_fs(self) -> ConsoleFS:
        host = self.config.get("console_host", "")
        if not host:
            raise ValueError("console_host is not configured")
        return Ps3Ftp(
            host,
            int(self.config.get("console_port", 21)),
            self.config.get("console_user", "anonymous"),
            self.config.get("console_pass", ""),
        )

    def make_console_scanner(
        self, fs: ConsoleFS | None = None, progress_cb=None, cancel: threading.Event | None = None
    ) -> ScanConsole:
        return ScanConsole(fs or self.make_console_fs(), progress_cb, cancel)

    def make_sender(self, fs: ConsoleFS | None = None) -> SendToConsole:
        host = self.config.get("console_host", "")
        limit = max(1.0, float(self.config.get("console_install_timeout_min", 20) or 20)) * 60
        installer = None
        if self.config.get("console_webman_install") and host:
            web = WebmanHttp(host, install_read_timeout=limit)
            if web.detect():
                installer = web
        return SendToConsole(fs or self.make_console_fs(), installer, install_timeout=limit)

    def make_power(self, host: str | None = None) -> ConsolePowerControl:
        host = (host or self.config.get("console_host", "")).strip()
        if not host:
            raise ValueError("console_host is not configured")
        return ConsolePowerControl(WebmanHttp(host))

    def make_rpcs3_source(self, games_yml: Path | str | None = None) -> Rpcs3GameSource:
        path = games_yml or self.config.get("rpcs3_games_yml")
        if not path:
            raise ValueError("games.yml path not given")
        return Rpcs3GameSource(path, self.titledb.get_name)


def build_context(
    *,
    config_path: Path | str | None = None,
    legacy_config_path: Path | str | None = "./config.json",
    titledb_path: Path | str | None = None,
    bundled_titledb: Path | str | None = PROJECT_ROOT / "titledb.json",
    loc_dir: Path | str | None = None,
    release_file: Path | str | None = PROJECT_ROOT / "release.json",
    pem_file: Path | str = PROJECT_ROOT / "sony.pem",
    refresh_titledb: bool = False,
    credentials: CredentialStore | None = None,
) -> AppContext:
    """Create the default object graph. Pass paths to override (tests, portable mode)."""
    credentials = credentials if credentials is not None else KeyringCredentialStore()
    config_store = JsonConfigStore(config_path, legacy_config_path, secrets=credentials)
    config = config_store.load()

    if config.get("use_proxy"):
        user, pwd = credentials.get_proxy_credentials()
        config["proxy_user"], config["proxy_pass"] = user, pwd
    else:
        config["proxy_user"] = config["proxy_pass"] = None

    def proxies() -> dict[str, str]:
        return proxies_from_config(config)

    loc = Loc(loc_dir, config.get("currentLoc", "en"))
    titledb = JsonTitleDB(
        titledb_path or config_store.path.parent / "titledb.json",
        bundled_titledb,
        proxies=proxies,
        auto_update=lambda: bool(config.get("update_titledb", True)),
    )
    if refresh_titledb:
        titledb.refresh()

    source = SonyUpdateSource(
        bypass_ssl=lambda: bool(config.get("bypass_ssl", True)),
        proxies=proxies,
        pem_file=pem_file,
    )
    downloader = HttpDownloader(proxies=proxies)
    checker = (
        GithubReleaseChecker.from_file(release_file, proxies=proxies)
        if release_file and Path(release_file).is_file()
        else None
    )
    return AppContext(
        config=config,
        config_store=config_store,
        credentials=credentials,
        loc=loc,
        titledb=titledb,
        update_source=source,
        downloader=downloader,
        check_updates=CheckUpdates(source, titledb),
        queue=DownloadQueue(downloader, lambda: config),
        release_checker=checker,
    )
