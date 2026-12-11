import os

# Must run before anything imports ``keyring``: never pick a real (D-Bus) backend in tests.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"

import hashlib  # noqa: E402

import keyring  # noqa: E402
import keyring.backends.null  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(autouse=True, scope="session")
def _no_real_keyring():
    """Route every keyring call in the test session to the null backend (no D-Bus, no hang)."""
    previous = keyring.get_keyring()
    keyring.set_keyring(keyring.backends.null.Keyring())
    yield
    keyring.set_keyring(previous)


def make_pkg(payload: bytes = b"x" * 5000) -> tuple[bytes, str]:
    """Return (pkg bytes, sha1 hex): PKG trailer = sha1(data) + 12 padding bytes."""
    digest = hashlib.sha1(payload).digest()
    return payload + digest + b"\0" * 12, digest.hex()


@pytest.fixture
def pkg():
    return make_pkg()
