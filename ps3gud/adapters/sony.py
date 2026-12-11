"""UpdateSource backed by Sony's ``<ID>-ver.xml`` update metadata."""

from __future__ import annotations

import logging
import ssl
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import requests
import requests.adapters
from urllib3.exceptions import InsecureRequestWarning

from ps3gud.domain.models import Patch, TitleUpdates
from ps3gud.ports.errors import UpdateSourceError

log = logging.getLogger(__name__)

SONY_HOST = "https://a0.ww.np.dl.playstation.net"
SONY_BASE = SONY_HOST + "/tpl/np/"
DEFAULT_PEM = Path(__file__).resolve().parents[2] / "sony.pem"
FALLBACK_SYSVER = "1.1000"  # some titles (e.g. BCUS98132) omit ps3_system_ver

requests.packages.urllib3.disable_warnings(category=InsecureRequestWarning)


class SonySSLContextAdapter(requests.adapters.HTTPAdapter):
    def __init__(self, bypass_ssl: bool = False, **kwargs: Any) -> None:
        self.bypass_ssl = bypass_ssl
        super().__init__(**kwargs)

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        context = ssl.create_default_context()
        if self.bypass_ssl:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        else:
            context.set_ciphers("DEFAULT:@SECLEVEL=1")
        kwargs["ssl_context"] = context
        return super().init_poolmanager(*args, **kwargs)


def normalize_title_id(title_id: str) -> str:
    return title_id.strip().upper().replace("-", "")


def ver_xml_url(title_id: str) -> str:
    return f"{SONY_BASE}{title_id}/{title_id}-ver.xml"


def parse_ver_xml(content: bytes, title_id: str) -> TitleUpdates:
    """Parse Sony's ver.xml. Raises ``ET.ParseError`` on broken XML."""
    root = ET.fromstring(content)
    patches: list[Patch] = []
    title = ""
    if root.attrib.get("titleid", "") == title_id:
        for tag in root:
            for package in tag:
                attr = package.attrib
                try:
                    pkg_title = (package.findtext("paramsfo/TITLE") or "").strip() or None
                    patch = Patch(
                        title_id=title_id,
                        version=attr["version"],
                        size=int(attr["size"]),
                        sha1=attr["sha1sum"],
                        url=attr["url"],
                        ps3_system_ver=attr.get("ps3_system_ver", FALLBACK_SYSVER),
                        title=pkg_title,
                    )
                except (KeyError, ValueError):
                    log.warning("Skipping malformed package entry for %s: %s", title_id, attr)
                    continue
                patches.append(patch)
                title = pkg_title or title
    return TitleUpdates(title_id=title_id, title=title, patches=patches)


class SonyUpdateSource:
    """Implements ``UpdateSource``.

    ``config`` is a callable returning the live config mapping (``bypass_ssl``),
    ``proxies`` a callable returning a requests proxies dict.
    """

    def __init__(
        self,
        *,
        bypass_ssl: Callable[[], bool] | bool = True,
        proxies: Callable[[], Mapping[str, str]] | None = None,
        session: requests.Session | None = None,
        pem_file: Path | str = DEFAULT_PEM,
        timeout: float = 30.0,
    ) -> None:
        self._bypass = bypass_ssl if callable(bypass_ssl) else (lambda: bypass_ssl)
        self._proxies = proxies or (lambda: {})
        self._pem = str(pem_file)
        self._timeout = timeout
        self._own_session = session is None
        self._session = session or requests.Session()
        self._mounted_bypass: bool | None = None
        self._ensure_adapter()

    def _ensure_adapter(self) -> None:
        """(Re)mount the SSL adapter when the ``bypass_ssl`` setting changed."""
        if not self._own_session:
            return
        bypass = bool(self._bypass())
        if bypass != self._mounted_bypass:
            self._session.mount(SONY_HOST, SonySSLContextAdapter(bypass_ssl=bypass))
            self._mounted_bypass = bypass

    def fetch(self, title_id: str) -> TitleUpdates | None:
        title_id = normalize_title_id(title_id)
        url = ver_xml_url(title_id)
        self._ensure_adapter()
        verify: bool | str = False if self._bypass() else self._pem
        try:
            resp = self._session.get(
                url, verify=verify, proxies=dict(self._proxies()), timeout=self._timeout
            )
        except requests.exceptions.RequestException as exc:
            raise UpdateSourceError(f"{url}: {exc}", kind="network") from exc
        if resp.status_code == 404 or len(resp.content) == 0:
            # empty file happens for titles like BCAS20074
            log.info("No update metadata for %s", title_id)
            return None
        try:
            return parse_ver_xml(resp.content, title_id)
        except ET.ParseError as exc:
            raise UpdateSourceError(f"broken ver.xml for {title_id}", kind="parse") from exc
