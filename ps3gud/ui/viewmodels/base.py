"""Shared plumbing for view models (no widgets here)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import QObject, Signal

Translate = Callable[..., str]


def identity_tr(key: str, args: Sequence[Any] = ()) -> str:
    """Fallback translator: the key itself (used when no ``Loc`` is injected)."""
    return key.format(*args) if args and "{" in key else key


class BaseViewModel(QObject):
    message = Signal(str)  # status-bar text
    error = Signal(str)  # non fatal error (status bar / log)
    fatal = Signal(str)  # needs a modal message box
    busyChanged = Signal(bool)

    def __init__(self, tr: Translate | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.tr_ = tr or identity_tr
        self.log = logging.getLogger("ps3gud.ui." + type(self).__name__)

    def t(self, key: str, *args: Any) -> str:
        return self.tr_(key, list(args))

    def say(self, text: str) -> None:
        self.log.info(text)
        self.message.emit(text)

    def fail(self, text: str, *, fatal: bool = False) -> None:
        self.log.error(text)
        self.error.emit(text)
        if fatal:
            self.fatal.emit(text)
