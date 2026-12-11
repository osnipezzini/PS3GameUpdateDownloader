import hashlib

import pytest


def make_pkg(payload: bytes = b"x" * 5000) -> tuple[bytes, str]:
    """Return (pkg bytes, sha1 hex): PKG trailer = sha1(data) + 12 padding bytes."""
    digest = hashlib.sha1(payload).digest()
    return payload + digest + b"\0" * 12, digest.hex()


@pytest.fixture
def pkg():
    return make_pkg()
