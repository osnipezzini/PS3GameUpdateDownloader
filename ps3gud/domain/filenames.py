"""Fallback title-ID extraction from file names when the ISO cannot be read."""

from __future__ import annotations

import re

_TITLE_ID_RE = re.compile(r"\b([BN][A-Z]{3})[-_ ]?([0-9]{5})\b", re.IGNORECASE)


def title_id_from_name(name: str) -> str | None:
    """Return the PS3 title ID embedded in ``name``, normalised.

    Separators are dropped and the result is upper-case, e.g.
    ``"Game [BCUS98114].iso"`` -> ``"BCUS98114"``. Returns None if no
    title-ID pattern is present.
    """
    match = _TITLE_ID_RE.search(name)
    if match is None:
        return None
    return (match.group(1) + match.group(2)).upper()


def parse_title_id(text: str) -> str | None:
    """Return ``text`` as a normalised title ID if it *is* one, else None.

    Unlike :func:`title_id_from_name` the whole string must match, so free
    text such as a game name never counts as a title ID.
    """
    match = _TITLE_ID_RE.fullmatch(text.strip())
    if match is None:
        return None
    return (match.group(1) + match.group(2)).upper()
