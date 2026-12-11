"""Version string parsing and comparison for PS3 update packages."""

from __future__ import annotations

_DIGITS = frozenset("0123456789")


def parse_version(s: str) -> tuple[int, ...]:
    """Parse a dotted numeric version such as ``"01.05"`` into ``(1, 5)``.

    Surrounding whitespace is ignored. Raises ``ValueError`` for empty or
    non-numeric input.
    """
    text = s.strip()
    if not text:
        raise ValueError("empty version string")
    result: list[int] = []
    for part in text.split("."):
        if not part or not set(part) <= _DIGITS:
            raise ValueError(f"invalid version string: {s!r}")
        result.append(int(part))
    return tuple(result)


def is_newer(candidate: str, installed: str | None) -> bool:
    """Return True if ``candidate`` is strictly newer than ``installed``.

    ``installed=None`` means nothing is installed, so any candidate is newer.
    Missing trailing components compare as zero (``"1.0"`` == ``"1.0.0"``).
    """
    if installed is None:
        return True
    new = parse_version(candidate)
    old = parse_version(installed)
    width = max(len(new), len(old))
    return _pad(new, width) > _pad(old, width)


def _pad(version: tuple[int, ...], width: int) -> tuple[int, ...]:
    return version + (0,) * (width - len(version))
