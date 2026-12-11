"""Tiny helper so widgets can re-apply translated texts after a language change."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class Texts:
    def __init__(self, tr: Callable[..., str]) -> None:
        self.tr = tr
        self._items: list[tuple[Callable[[str], Any], str, tuple]] = []

    def bind(self, setter: Callable[[str], Any], key: str, *args: Any) -> None:
        self._items.append((setter, key, args))
        setter(self.tr(key, list(args)))

    def apply(self) -> None:
        for setter, key, args in self._items:
            setter(self.tr(key, list(args)))
