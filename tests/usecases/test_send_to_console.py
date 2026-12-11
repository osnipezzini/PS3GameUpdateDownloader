import threading

import pytest

from ps3gud.usecases.send_to_console import MAX_REMOTE_NAME, SendToConsole, sanitize_pkg_name
from tests.usecases.fakes import FakeConsoleFS


def test_upload_and_verify(tmp_path):
    a = tmp_path / "A [x].pkg"
    a.write_bytes(b"12345678")
    fs = FakeConsoleFS()
    events = []
    res = SendToConsole(fs).send([a], events.append)
    assert res[0].ok and res[0].remote_path == "/dev_hdd0/packages/A_x_.pkg"
    assert fs.files["/dev_hdd0/packages/A_x_.pkg"] == b"12345678"
    prog = [e for e in events if hasattr(e, "bytes_done")]
    assert prog[-1].bytes_done == prog[-1].bytes_total == 8
    assert fs.connected is False  # FTP closed after phase 1
    assert "/dev_hdd0/packages" in fs.dirs


def test_size_mismatch_reported(tmp_path):
    a = tmp_path / "a.pkg"
    a.write_bytes(b"12345678")
    fs = FakeConsoleFS()
    fs.corrupt_uploads = True
    res = SendToConsole(fs).send([a])
    assert not res[0].ok and "size mismatch" in res[0].error


def test_cancel(tmp_path):
    a = tmp_path / "a.pkg"
    a.write_bytes(b"1")
    ev = threading.Event()
    ev.set()
    res = SendToConsole(FakeConsoleFS()).send([a], cancel=ev)
    assert not res[0].ok and res[0].not_started and res[0].error is None


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Game [BLUS30443] v1.02.pkg", "Game_BLUS30443_v1.02.pkg"),
        ("Ação & Co (EU)!!.pkg", "A_o_Co_EU_.pkg"),
        ("a   b\t\tc.pkg", "a_b_c.pkg"),  # runs collapse to one underscore
        ("plain-name_1.0.pkg", "plain-name_1.0.pkg"),  # allowed set left alone
        ("UPPER.PKG", "UPPER.PKG"),  # extension kept as given
        ("x.PKG.tmp", "x.PKG.tmp"),  # no .pkg suffix: sanitised whole, dots kept
        (".pkg", "package.pkg"),  # nothing left to name it with
        ("..", "package"),  # never a path traversal component
        ("", "package"),
    ],
)
def test_sanitize_pkg_name(name, expected):
    assert sanitize_pkg_name(name) == expected


def test_sanitize_caps_length_and_keeps_extension():
    name = "x" * 300 + ".pkg"
    out = sanitize_pkg_name(name)
    assert len(out) == MAX_REMOTE_NAME
    assert out.endswith(".pkg") and out == "x" * (MAX_REMOTE_NAME - 4) + ".pkg"


def test_sanitize_length_cap_applies_after_replacement():
    out = sanitize_pkg_name("é" + "a" * 200 + ".pkg")
    assert len(out) == MAX_REMOTE_NAME and out.endswith(".pkg")
    assert out == "_" + "a" * (MAX_REMOTE_NAME - 5) + ".pkg"


def test_remote_path_uses_sanitised_name(tmp_path):
    p = tmp_path / "Foo: Bar (v2).pkg"
    p.write_bytes(b"1")
    fs = FakeConsoleFS()
    res = SendToConsole(fs).send([p])
    assert res[0].ok and res[0].remote_path == "/dev_hdd0/packages/Foo_Bar_v2_.pkg"
    assert "/dev_hdd0/packages/Foo_Bar_v2_.pkg" in fs.files
