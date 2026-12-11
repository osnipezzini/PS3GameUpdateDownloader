import json

import pytest

from ps3gud.adapters.config_json import JsonConfigStore
from ps3gud.domain.settings import DEFAULTS, proxies_from_config


def test_defaults_and_roundtrip(tmp_path):
    s = JsonConfigStore(tmp_path / "c" / "config.json", legacy_path=None)
    cfg = s.load()
    assert cfg == DEFAULTS
    cfg["verify"] = False
    cfg["proxy_pass"] = "secret"
    s.save(cfg)
    stored = json.loads(s.path.read_text())
    assert "proxy_pass" not in stored and stored["verify"] is False
    assert s.load()["verify"] is False


def test_migrates_legacy(tmp_path):
    legacy = tmp_path / "config.json"
    legacy.write_text(json.dumps({"dldir": "/x"}))
    s = JsonConfigStore(tmp_path / "new" / "config.json", legacy_path=legacy)
    assert s.migrated_from == legacy
    assert s.load()["dldir"] == "/x"


def test_corrupt_falls_back(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("{nope")
    assert JsonConfigStore(p, legacy_path=None).load() == DEFAULTS


def test_proxies():
    cfg = dict(
        DEFAULTS,
        use_proxy=True,
        proxy_ip="1.2.3.4",
        proxy_port="1080",
        proxy_user="u",
        proxy_pass="p",
    )
    assert proxies_from_config(cfg)["https"] == "socks5://u:p@1.2.3.4:1080"
    assert proxies_from_config(DEFAULTS) == {}


# ---- console password lives in the keyring -------------------------------------------

from ps3gud.adapters.keyring_store import KeyringCredentialStore  # noqa: E402


class MemorySecrets:
    """In-memory stand-in for the OS keyring (console password only)."""

    def __init__(self, value=None, fail=False):
        self.value = value
        self.fail = fail
        self.sets = 0

    def get_console_password(self):
        return self.value

    def set_console_password(self, password):
        if self.fail:
            raise RuntimeError("no keyring backend")
        self.sets += 1
        self.value = password


class MemoryBackend:
    """Fake ``keyring`` module: get_password/set_password over a dict."""

    def __init__(self):
        self.store = {}

    def get_password(self, service, user):
        return self.store.get((service, user))

    def set_password(self, service, user, password):
        self.store[(service, user)] = password


class BrokenBackend:
    def get_password(self, service, user):
        raise RuntimeError("locked")

    def set_password(self, service, user, password):
        raise RuntimeError("locked")


def test_console_password_goes_to_keyring_not_json(tmp_path):
    secrets = MemorySecrets()
    s = JsonConfigStore(tmp_path / "config.json", legacy_path=None, secrets=secrets)
    cfg = s.load()
    cfg.update(console_host="192.168.1.5", console_pass="hunter2", verify=False)
    s.save(cfg)
    stored = json.loads(s.path.read_text())
    assert "console_pass" not in stored and stored["console_host"] == "192.168.1.5"
    assert secrets.value == "hunter2"

    reloaded = JsonConfigStore(tmp_path / "config.json", legacy_path=None, secrets=secrets)
    assert reloaded.load()["console_pass"] == "hunter2"


def test_unchanged_console_password_is_not_rewritten(tmp_path):
    secrets = MemorySecrets("pw")
    s = JsonConfigStore(tmp_path / "config.json", legacy_path=None, secrets=secrets)
    cfg = s.load()
    s.save(cfg)
    s.save(cfg)
    assert secrets.sets == 0


def test_legacy_console_pass_is_migrated_to_keyring(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"dldir": "/x", "console_pass": "old-secret"}))
    secrets = MemorySecrets()
    s = JsonConfigStore(p, legacy_path=None, secrets=secrets)
    cfg = s.load()

    assert cfg["console_pass"] == "old-secret"
    assert secrets.value == "old-secret"
    stored = json.loads(p.read_text())
    assert "console_pass" not in stored and stored["dldir"] == "/x"
    assert not (tmp_path / "config.json.tmp").exists()


def test_legacy_console_pass_kept_in_json_when_keyring_fails(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"console_pass": "keepme"}))
    s = JsonConfigStore(p, legacy_path=None, secrets=MemorySecrets(fail=True))
    assert s.load()["console_pass"] == "keepme"  # not lost
    assert json.loads(p.read_text())["console_pass"] == "keepme"


def test_console_pass_stays_in_json_without_keyring(tmp_path):
    s = JsonConfigStore(tmp_path / "config.json", legacy_path=None)
    cfg = s.load()
    cfg["console_pass"] = "plain"
    s.save(cfg)
    assert json.loads(s.path.read_text())["console_pass"] == "plain"


def test_keyring_store_console_password_roundtrip():
    backend = MemoryBackend()
    kr = KeyringCredentialStore(backend)
    assert kr.get_console_password() is None
    kr.set_console_password("abc")
    assert kr.get_console_password() == "abc"
    kr.set_proxy_credentials("u", "p")
    assert kr.get_proxy_credentials() == ("u", "p")


def test_keyring_store_unavailable_backend():
    kr = KeyringCredentialStore(BrokenBackend())
    assert kr.get_console_password() is None
    assert kr.get_proxy_credentials() == (None, None)
    with pytest.raises(RuntimeError):
        kr.set_console_password("x")


def test_full_store_with_keyring_backend(tmp_path):
    backend = MemoryBackend()
    kr = KeyringCredentialStore(backend)
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"console_pass": "legacy"}))
    s = JsonConfigStore(p, legacy_path=None, secrets=kr)
    assert s.load()["console_pass"] == "legacy"
    assert backend.store[("ps3gud", "console_pass")] == "legacy"
    assert "console_pass" not in json.loads(p.read_text())
