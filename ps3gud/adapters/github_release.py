"""GitHub release check (asset lookup for notification and self-update)."""

from __future__ import annotations

import json
import logging
import platform
import sys
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReleaseCheck:
    status: str  # "new" | "up_to_date" | "no_asset" | "unreachable"
    version: str | None = None
    web_url: str | None = None
    download_url: str | None = None
    changelog: str = ""
    size: int | None = None  # asset size in bytes (from the release API)
    sha256_url: str | None = None  # ``<asset>.sha256`` companion file, if published


def archive_suffix() -> str:
    """Release asset suffix for this platform (legacy ``getArchiveSuffix``)."""
    if not getattr(sys, "frozen", False):
        return "source"
    system = platform.system()
    suffix = {"Windows": "win", "Linux": "linux"}.get(system, "")
    return suffix + ("32" if platform.architecture()[0] == "32bit" else "64")


class GithubReleaseChecker:
    """``release_info``: contents of release.json (version, author, repo, ...)."""

    def __init__(
        self,
        release_info: Mapping[str, Any],
        *,
        proxies: Callable[[], Mapping[str, str]] | None = None,
        session: requests.Session | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.release = dict(release_info)
        self._proxies = proxies or (lambda: {})
        self._session = session or requests.Session()
        self._timeout = timeout

    @classmethod
    def from_file(cls, path: Path | str, **kwargs: Any) -> GithubReleaseChecker:
        return cls(json.loads(Path(path).read_text(encoding="utf8")), **kwargs)

    @property
    def version(self) -> str:
        return self.release["version"]

    @property
    def commit_id(self) -> str:
        return self.release.get("commitid", "None")

    def check(self) -> ReleaseCheck:
        author, repo = self.release["author"], self.release["repo"]
        url = f"https://api.github.com/repos/{author}/{repo}/releases/latest"
        try:
            resp = self._session.get(url, proxies=dict(self._proxies()), timeout=self._timeout)
            data = resp.json()
        except (requests.exceptions.RequestException, ValueError) as exc:
            log.warning("Release check failed: %s", exc)
            return ReleaseCheck("unreachable")
        tag = data.get("tag_name")
        if not tag or not self.version < tag:
            return ReleaseCheck("up_to_date", version=tag)
        suffix = archive_suffix() + ".zip"
        asset = next(
            (a for a in data.get("assets", []) if a["browser_download_url"].endswith(suffix)),
            None,
        )
        if asset is None:
            return ReleaseCheck("no_asset", version=tag)
        sha_asset = next(
            (
                a
                for a in data.get("assets", [])
                if a["browser_download_url"].endswith(suffix + ".sha256")
            ),
            None,
        )
        return ReleaseCheck(
            "new",
            version=tag,
            web_url=f"https://github.com/{urllib.parse.quote(author)}/{urllib.parse.quote(repo)}/releases/latest",
            download_url=asset["browser_download_url"],
            changelog=str(data.get("body", "")).replace("```", ""),
            size=asset.get("size"),
            sha256_url=sha_asset["browser_download_url"] if sha_asset else None,
        )
