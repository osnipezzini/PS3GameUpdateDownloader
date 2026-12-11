"""PKG integrity: the SHA1 of a PS3 .pkg is stored in its last 32 bytes."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

_TRAILER = 32
_CHUNK = 1 << 20


def pkg_sha1(path: str | Path) -> str | None:
    """Return the SHA1 (hex) of the PKG data, or None if it doesn't match the embedded hash.

    The hash is computed over the file minus its last 32 bytes; the first 20 of
    those bytes hold the expected digest (legacy ``_sha1File`` semantics).
    """
    size = os.path.getsize(path)
    if size < _TRAILER:
        return None
    sha = hashlib.sha1()
    with open(path, "rb") as f:
        remaining = size - _TRAILER
        while remaining > 0:
            chunk = f.read(min(_CHUNK, remaining))
            if not chunk:
                return None
            sha.update(chunk)
            remaining -= len(chunk)
        embedded = f.read(_TRAILER).hex()[:40]
    digest = sha.hexdigest()
    return digest if digest == embedded else None
