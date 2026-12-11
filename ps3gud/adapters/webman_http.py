"""Optional webMAN MOD web-server integration (detect, install PKGs, power control).

Commands used (webMAN MOD wiki, "Web Commands":
https://github.com/aldostools/webMAN-MOD/wiki/Web-Commands):

* ``/install.ps3/<pkg-path>``  - "install a pkg stored in the path specified and
  delete the pkg after installation"
* ``/install_ps3/<pkg-path>``  - "install & keep the pkg"
* ``/restart.ps3``             - "restart the PS3 console" (VSH restart)
* ``/reboot.ps3?soft``         - "soft reboot"
* ``/reboot.ps3?quick``        - "quick reboot (load LPAR id 1)"
* ``/reboot.ps3?hard`` (and plain ``/reboot.ps3``) - "hard reboot"
* ``/shutdown.ps3``            - "shutdown the PS3 console"

The webMAN file server also exposes the console file system, which is used to
read ``/dev_hdd0/game/<TITLEID>/PARAM.SFO`` without touching FTP.
"""

from __future__ import annotations

import logging
import urllib.parse

import requests

from ps3gud.domain.models import InstallResponse
from ps3gud.domain.sfo import SfoError, sfo_info
from ps3gud.ports.errors import ConsolePowerError

log = logging.getLogger(__name__)

POWER_RESTART_PATHS = {
    "restart": "/restart.ps3",
    "soft": "/reboot.ps3?soft",
    "quick": "/reboot.ps3?quick",
    "hard": "/reboot.ps3?hard",
}
SHUTDOWN_PATH = "/shutdown.ps3"
_UNREACHABLE_HINTS = ("refused", "unreachable", "resolution", "name or service", "no route")


class WebmanHttp:
    def __init__(
        self,
        host: str,
        port: int = 80,
        *,
        session: requests.Session | None = None,
        timeout: float = 5.0,
        connect_timeout: float = 5.0,
        install_read_timeout: float = 1200.0,
    ) -> None:
        self.base = f"http://{host}" + (f":{port}" if int(port) != 80 else "")
        self._session = session or requests.Session()
        if session is None:
            self._session.trust_env = False  # LAN target: never go through the proxy
        self._timeout = timeout
        self._connect_timeout = connect_timeout
        self.install_read_timeout = install_read_timeout

    def detect(self) -> bool:
        try:
            resp = self._session.get(self.base + "/", timeout=self._timeout)
        except requests.exceptions.RequestException as exc:
            log.debug("webMAN detection failed: %s", exc)
            return False
        text = resp.text.lower() if resp.ok else ""
        return "webman" in text or "webman" in resp.headers.get("Server", "").lower()

    # ---- install ---------------------------------------------------------------------

    def install_url(self, remote_pkg_path: str, keep: bool = False) -> str:
        """``/install_ps3/...`` keeps the pkg, ``/install.ps3/...`` deletes it afterwards."""
        if not remote_pkg_path.startswith("/"):
            remote_pkg_path = "/" + remote_pkg_path
        cmd = "install_ps3" if keep else "install.ps3"
        return f"{self.base}/{cmd}{urllib.parse.quote(remote_pkg_path, safe='/')}"

    def install(self, remote_pkg_path: str, *, keep: bool = True) -> InstallResponse:
        """Blocks until webMAN answers (it only does so once the install ends)."""
        url = self.install_url(remote_pkg_path, keep)
        try:
            resp = self._session.get(
                url, timeout=(self._connect_timeout, self.install_read_timeout)
            )
        except requests.exceptions.ConnectTimeout as exc:
            return InstallResponse("failed", f"connect timeout: {exc}")
        except requests.exceptions.ReadTimeout:
            return InstallResponse("timeout")  # the console may still be installing
        except requests.exceptions.RequestException as exc:
            log.warning("webMAN install request failed: %s", exc)
            return InstallResponse("failed", str(exc))
        if resp.status_code >= 400:
            return InstallResponse("failed", f"HTTP {resp.status_code}")
        return InstallResponse("ok")

    def installed_version(self, title_id: str) -> str | None:
        url = f"{self.base}/dev_hdd0/game/{urllib.parse.quote(title_id.upper())}/PARAM.SFO"
        try:
            resp = self._session.get(url, timeout=self._timeout)
            if resp.status_code != 200:
                return None
            return sfo_info(resp.content).app_ver
        except (requests.exceptions.RequestException, SfoError, ValueError) as exc:
            log.debug("PARAM.SFO read for %s failed: %s", title_id, exc)
            return None

    # ---- power ---------------------------------------------------------------------------

    def _fire(self, path: str) -> None:
        """Send a command and do not wait for the answer: the console goes down."""
        try:
            self._session.get(self.base + path, timeout=(self._connect_timeout, 3.0))
        except requests.exceptions.ConnectTimeout as exc:
            raise ConsolePowerError(f"console not reachable: {exc}") from exc
        except requests.exceptions.ReadTimeout:
            log.info("%s sent (no answer, console going down)", path)
        except requests.exceptions.ConnectionError as exc:
            if any(h in str(exc).lower() for h in _UNREACHABLE_HINTS):
                raise ConsolePowerError(f"console not reachable: {exc}") from exc
            log.info("%s sent (connection reset, console going down)", path)  # reset after send
        except requests.exceptions.RequestException as exc:
            raise ConsolePowerError(str(exc)) from exc

    def restart(self, mode: str = "soft") -> None:
        try:
            path = POWER_RESTART_PATHS[mode]
        except KeyError:
            raise ValueError(f"unknown restart mode: {mode}") from None
        self._fire(path)

    def shutdown(self) -> None:
        self._fire(SHUTDOWN_PATH)
