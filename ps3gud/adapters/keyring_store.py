"""CredentialStore on top of the OS keyring (same service/keys as the legacy app)."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

SERVICE = "ps3gud"
CONSOLE_PASS_KEY = "console_pass"


class KeyringCredentialStore:
    def __init__(self, backend=None) -> None:  # noqa: ANN001 - module with get/set_password
        if backend is None:
            import keyring

            backend = keyring
        self._kr = backend

    def get_proxy_credentials(self) -> tuple[str | None, str | None]:
        try:
            return (
                self._kr.get_password(SERVICE, "proxy_user"),
                self._kr.get_password(SERVICE, "proxy_pass"),
            )
        except Exception as exc:  # keyring raises many backend specific errors
            log.warning("Keyring unavailable: %s", exc)
            return (None, None)

    def set_proxy_credentials(self, user: str, password: str) -> None:
        try:
            self._kr.set_password(SERVICE, "proxy_pass", password)
            self._kr.set_password(SERVICE, "proxy_user", user)
        except Exception as exc:
            log.warning("Could not store credentials in keyring: %s", exc)
            raise

    def get_console_password(self) -> str | None:
        try:
            return self._kr.get_password(SERVICE, CONSOLE_PASS_KEY)
        except Exception as exc:  # keyring raises many backend specific errors
            log.warning("Keyring unavailable: %s", exc)
            return None

    def set_console_password(self, password: str) -> None:
        try:
            self._kr.set_password(SERVICE, CONSOLE_PASS_KEY, password)
        except Exception as exc:
            log.warning("Could not store console password in keyring: %s", exc)
            raise
