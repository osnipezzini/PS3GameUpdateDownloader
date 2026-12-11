"""Configuration keys/defaults (identical to the legacy ``config.json``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

DEFAULTS: dict[str, Any] = {
    "dldir": "./downloadedPKGs",
    "verify": True,
    "checkIfAlreadyDownloaded": True,
    "storageThresholdNew": 5,
    "currentLoc": "en",
    "checkForNewRelease": True,
    "bypass_ssl": True,
    "add_all_updates_to_queue_automatically": False,
    "use_proxy": False,
    "proxy_ip": "",
    "proxy_port": "",
    "proxy_user": None,
    "proxy_pass": None,
    "dont_show_again_keyring_support": False,
    "rename_pkgs": True,
    "update_titledb": True,
    # new keys (console / RPCS3 integration)
    "console_host": "",
    "console_port": 21,
    "console_user": "anonymous",
    "console_pass": "",
    "console_webman_install": False,
    "console_webman_delete_pkg": False,  # /install.ps3 (delete) instead of /install_ps3 (keep)
    # per-pkg limit for the webMAN install (HTTP wait + polling)
    "console_install_timeout_min": 20,
    "rpcs3_games_yml": "",
}


def proxies_from_config(cfg: Mapping[str, Any]) -> dict[str, str]:
    """Build a ``requests`` proxies dict (SOCKS5) as the legacy app did."""
    if not (cfg.get("use_proxy") and cfg.get("proxy_ip") != "" and cfg.get("proxy_port") != ""):
        return {}
    auth = ""
    user, pwd = cfg.get("proxy_user"), cfg.get("proxy_pass")
    if user is not None:
        auth = f"{user}:"
        if pwd is not None:
            auth += f"{pwd}@"
    url = f"socks5://{auth}{cfg.get('proxy_ip')}:{cfg.get('proxy_port')}"
    return {"http": url, "https": url}


def percent(done: int, total: int) -> int:
    """Integer percentage clamped to 0..100 (safe for any byte count)."""
    if total <= 0 or done <= 0:
        return 0
    return min(100, int(done * 100 // total))


def format_size(size: float) -> str:
    """Human readable size (KiB/MiB/GiB), same thresholds as legacy ``formatSize``."""
    size = float(size)
    if 1023 < size < 1024 * 1024:
        return f"{size / 1024:.2f}KiB"
    if 1024 * 1024 - 1 < size < 1024**3:
        return f"{size / 1024 / 1024:.2f}MiB"
    if size > 1024**3 - 1:
        return f"{size / 1024**3:.2f}GiB"
    return f"{int(size) if size == int(size) else size}B"


def filter_illegal_chars(name: str, system: str | None = None) -> str:
    """Strip characters illegal in file names on the current OS (legacy behaviour)."""
    import platform

    system = system or platform.system()
    if system == "Windows":
        bad = [":", "/", "\\", "*", "?", "<", ">", '"', "|"]
    elif system == "Darwin":
        bad = ["/", "\x00", ":"]
    else:
        bad = ["/", "\x00"]
    for ch in bad:
        name = name.replace(ch, "")
    return name
