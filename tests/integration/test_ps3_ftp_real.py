"""Ps3Ftp against a real pyftpdlib server on 127.0.0.1 (ephemeral port)."""

from __future__ import annotations

import contextlib
import ftplib
import logging
import socket
import threading
import time
import warnings
from pathlib import Path

import pytest
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler
from pyftpdlib.servers import FTPServer

from ps3gud.adapters.ps3_ftp import Ps3Ftp
from ps3gud.domain.sfo import build_sfo
from ps3gud.ports.errors import (
    ConsoleConnectionError,
    ConsolePathNotFoundError,
    UploadCancelledError,
)
from ps3gud.usecases.scan_console import ScanConsole
from tests.domain.test_iso9660 import build_iso

logging.getLogger("pyftpdlib").setLevel(logging.ERROR)

BLOCK = 65536


# ---- fixtures ---------------------------------------------------------------------


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def ps3_root(tmp_path: Path) -> Path:
    root = tmp_path / "ps3"
    _write(
        root / "dev_hdd0/game/BLUS30443/PARAM.SFO",
        build_sfo(
            {"TITLE_ID": "BLUS30443", "TITLE": "Game", "CATEGORY": "GD", "APP_VER": "01.02"}
        ),
    )
    _write(
        root / "dev_hdd0/game/NPUB12345/PARAM.SFO",
        build_sfo({"TITLE_ID": "NPUB12345", "TITLE": "Digital Game", "CATEGORY": "HG"}),
    )
    # noise seen on a real console: homebrew, app, data folder named differently, orphan patch
    for folder, tid, cat, ver in (
        ("ZUKOSTORE", "ZUKOSTORE", "GD", "04.70"),
        ("NPUP10028", "NPUP10028", "AT", "03.03"),
        ("BCUS98296", "BCUS99247", "GD", None),
        ("BLES00410", "BLES00410", "GD", "01.04"),
    ):
        e = {"TITLE_ID": tid, "TITLE": folder, "CATEGORY": cat}
        if ver:
            e["APP_VER"] = ver
        _write(root / f"dev_hdd0/game/{folder}/PARAM.SFO", build_sfo(e))
    _write(root / "dev_hdd0/GAMES/BLES02258/PS3_GAME/PS3GAME.INI", b"x")
    _write(
        root / "dev_hdd0/GAMES/My Game/PS3_GAME/PARAM.SFO",
        build_sfo(
            {"TITLE_ID": "BLES01234", "TITLE": "My Game", "CATEGORY": "DG", "APP_VER": "01.00"}
        ),
    )
    disc_sfo = build_sfo(
        {"TITLE_ID": "BLUS30443", "TITLE": "Disc Game", "CATEGORY": "DG", "APP_VER": "01.01"}
    )
    _write(root / "dev_hdd0/PS3ISO/Disc Game [BLUS30443].iso", build_iso(disc_sfo))
    _write(root / "dev_hdd0/PS3ISO/Some Game [BCUS98114].iso", b"this is not an iso " * 500)
    return root


@pytest.fixture
def server(ps3_root: Path):
    """Anonymous pyftpdlib server rooted at ``ps3_root``; yields (host, port)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # pyftpdlib warns about anonymous write access
        authorizer = DummyAuthorizer()
        authorizer.add_anonymous(str(ps3_root), perm="elradfmwMT")
        handler = FTPHandler
        handler.authorizer = authorizer
        srv = FTPServer(("127.0.0.1", 0), handler)
    port = srv.socket.getsockname()[1]
    thread = threading.Thread(
        target=srv.serve_forever,
        kwargs={"timeout": 0.1, "blocking": True, "handle_exit": False},
        daemon=True,
    )
    thread.start()
    try:
        yield "127.0.0.1", port
    finally:
        srv.close_all()
        thread.join(5)


@pytest.fixture
def ftp(server):
    host, port = server
    client = Ps3Ftp(host, port, timeout=5)
    client.connect()
    try:
        yield client
    finally:
        client.close()


def _pattern(n: int) -> bytes:
    return bytes((i * 7 + i // 251) & 0xFF for i in range(n))


# ---- connection -----------------------------------------------------------------------


def test_closed_port_raises_connection_error_quickly():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    # socket closed: nothing listens on this port any more
    start = time.monotonic()
    with pytest.raises(ConsoleConnectionError):
        Ps3Ftp("127.0.0.1", port, timeout=5).connect()
    assert time.monotonic() - start < 2.0


# ---- listing / reading -----------------------------------------------------------------


def test_listdir(ftp):
    game = {e.name: e for e in ftp.listdir("/dev_hdd0/game")}
    assert set(game) == {
        "BLUS30443",
        "NPUB12345",
        "ZUKOSTORE",
        "NPUP10028",
        "BCUS98296",
        "BLES00410",
    } and all(e.is_dir for e in game.values())
    top = {e.name for e in ftp.listdir("/dev_hdd0")}
    assert {"game", "GAMES", "PS3ISO"} <= top
    names = {e.name for e in ftp.listdir("/dev_hdd0/PS3ISO")}
    assert names == {"Disc Game [BLUS30443].iso", "Some Game [BCUS98114].iso"}


def test_listdir_missing_path(ftp):
    with pytest.raises(ConsolePathNotFoundError):
        ftp.listdir("/dev_hdd0/nope")


def test_read_file(ftp, ps3_root):
    data = ftp.read_file("/dev_hdd0/game/BLUS30443/PARAM.SFO")
    assert data == (ps3_root / "dev_hdd0/game/BLUS30443/PARAM.SFO").read_bytes()
    with pytest.raises(ConsolePathNotFoundError):
        ftp.read_file("/dev_hdd0/game/NOPE/PARAM.SFO")


def test_read_range_offsets_and_early_abort(ftp, ps3_root):
    payload = _pattern(300_000)
    _write(ps3_root / "dev_hdd0/PS3ISO/blob.bin", payload)
    path = "/dev_hdd0/PS3ISO/blob.bin"
    conn_before = ftp._ftp

    assert ftp.read_range(path, 0, 10) == payload[:10]  # early abort
    assert ftp.read_range(path, 1000, 5000) == payload[1000:6000]
    assert ftp.read_range(path, BLOCK, BLOCK) == payload[BLOCK : 2 * BLOCK]  # block boundary
    assert ftp.read_range(path, 299_990, 100) == payload[299_990:]  # hits EOF
    assert ftp.read_range(path, 10, 0) == b""
    assert ftp.read_range(path, 5, 200_000) == payload[5:200_005]  # spans blocks

    # the connection survives early aborts: following commands still work on it
    assert ftp._ftp is conn_before
    assert [e.name for e in ftp.listdir("/dev_hdd0/PS3ISO")] == [
        e.name for e in ftp.listdir("/dev_hdd0/PS3ISO")
    ]
    assert ftp.read_range(path, 0, 4) == payload[:4]
    assert ftp._ftp is conn_before


# ---- size / exists / makedirs --------------------------------------------------------


def test_size_exists_makedirs(ftp, ps3_root):
    sfo = ps3_root / "dev_hdd0/game/BLUS30443/PARAM.SFO"
    assert ftp.size("/dev_hdd0/game/BLUS30443/PARAM.SFO") == sfo.stat().st_size
    assert ftp.size("/dev_hdd0/game/BLUS30443") is None  # directory
    assert ftp.size("/dev_hdd0/game/NOPE") is None  # missing
    assert ftp.exists("/dev_hdd0/game/BLUS30443")
    assert ftp.exists("/dev_hdd0/game/BLUS30443/PARAM.SFO")
    assert not ftp.exists("/dev_hdd0/game/NOPE")

    ftp.makedirs("/dev_hdd0/packages/sub/deeper")
    assert ftp.exists("/dev_hdd0/packages/sub/deeper")
    ftp.makedirs("/dev_hdd0/packages/sub/deeper")  # idempotent
    assert (ps3_root / "dev_hdd0/packages/sub/deeper").is_dir()


# ---- upload ------------------------------------------------------------------------------


def test_upload_fresh(ftp, ps3_root, tmp_path):
    local = tmp_path / "A [x].pkg"
    local.write_bytes(_pattern(300_000))
    ftp.makedirs("/dev_hdd0/packages")
    events = []
    ftp.upload(local, "/dev_hdd0/packages/A.pkg", lambda d, t: events.append((d, t)))
    assert (ps3_root / "dev_hdd0/packages/A.pkg").read_bytes() == local.read_bytes()
    assert events[-1] == (300_000, 300_000)
    assert ftp.size("/dev_hdd0/packages/A.pkg") == 300_000


def test_upload_resumes_from_partial(ftp, ps3_root, tmp_path):
    data = _pattern(400_000)
    local = tmp_path / "game.pkg"
    local.write_bytes(data)
    _write(ps3_root / "dev_hdd0/packages/game.pkg", data[:100_000])
    events = []
    ftp.upload(local, "/dev_hdd0/packages/game.pkg", lambda d, t: events.append((d, t)))
    assert events[0][0] > 100_000  # first progress event is past the resume point
    assert (ps3_root / "dev_hdd0/packages/game.pkg").read_bytes() == data


def test_upload_already_complete_is_skipped(ftp, ps3_root, tmp_path):
    local = tmp_path / "same.pkg"
    local.write_bytes(_pattern(1000))
    remote = ps3_root / "dev_hdd0/packages/same.pkg"
    _write(remote, b"Z" * 1000)  # same size, different content: must not be touched
    events = []
    ftp.upload(local, "/dev_hdd0/packages/same.pkg", lambda d, t: events.append((d, t)))
    assert events == [(1000, 1000)]
    assert remote.read_bytes() == b"Z" * 1000


def test_upload_cancel_then_resume(ftp, ps3_root, tmp_path):
    data = _pattern(500_000)
    local = tmp_path / "big.pkg"
    local.write_bytes(data)
    cancel = threading.Event()

    def progress(done, total):
        cancel.set()  # cancel after the first block

    ftp.makedirs("/dev_hdd0/packages")
    with pytest.raises(UploadCancelledError):
        ftp.upload(local, "/dev_hdd0/packages/big.pkg", progress, cancel=cancel)
    partial = (ps3_root / "dev_hdd0/packages/big.pkg").read_bytes()
    assert len(partial) < len(data)  # strict prefix: the server may not have flushed any of it
    assert data.startswith(partial)

    # the connection is dropped and rebuilt; subsequent operations still work
    assert [e.name for e in ftp.listdir("/dev_hdd0/packages")] == ["big.pkg"]
    ftp.upload(local, "/dev_hdd0/packages/big.pkg")
    assert (ps3_root / "dev_hdd0/packages/big.pkg").read_bytes() == data


def test_upload_pre_cancelled(ftp, tmp_path):
    local = tmp_path / "x.pkg"
    local.write_bytes(b"123")
    ev = threading.Event()
    ev.set()
    with pytest.raises(UploadCancelledError):
        ftp.upload(local, "/dev_hdd0/packages/x.pkg", cancel=ev)


def test_upload_retry_requeries_remote_size_after_drop(ftp, ps3_root, tmp_path):
    """Control channel dies mid-upload: the retry must resume from the server's
    current size, and the final content must match the local file."""
    data = _pattern(600_000)
    local = tmp_path / "retry.pkg"
    local.write_bytes(data)
    _write(ps3_root / "dev_hdd0/packages/retry.pkg", data[:50_000])
    dropped = []

    def progress(done, total):
        if not dropped:
            dropped.append(done)
            with contextlib.suppress(OSError):
                ftp._ftp.sock.shutdown(socket.SHUT_RDWR)  # simulate a dropped control link

    ftp.upload(local, "/dev_hdd0/packages/retry.pkg", progress)
    assert dropped
    assert (ps3_root / "dev_hdd0/packages/retry.pkg").read_bytes() == data


# ---- passive / active / control drops ---------------------------------------------------


class _NoPasvFTP(ftplib.FTP):
    def makepasv(self):
        raise OSError("passive port blocked")


def test_data_open_failure_falls_back_to_active(server, ps3_root):
    host, port = server
    client = Ps3Ftp(host, port, timeout=5, ftp_factory=_NoPasvFTP)
    with client:
        names = [e.name for e in client.listdir("/dev_hdd0/game")]
        assert "BLUS30443" in names and "NPUB12345" in names
        assert client.passive is False


def test_control_drop_reconnects_without_switching_to_active(server):
    host, port = server
    client = Ps3Ftp(host, port, timeout=5)
    with client:
        client.listdir("/dev_hdd0")
        client._ftp.sock.shutdown(socket.SHUT_RDWR)
        assert {e.name for e in client.listdir("/dev_hdd0")} >= {"game", "GAMES"}
        assert client.passive is True


# ---- full scan use case -----------------------------------------------------------------


def test_scan_console_end_to_end(ftp):
    games = ScanConsole(ftp).list_games()
    got = [
        (g.title_id, g.title, g.installed_version, g.source, g.base_present, g.path) for g in games
    ]
    assert got == [  # sorted by title, then id
        ("BLES00410", "BLES00410", "01.04", "patch_only", False, "/dev_hdd0/game/BLES00410"),
        # GAMES folder without PARAM.SFO: id and title from the folder name
        ("BLES02258", "BLES02258", None, "games_folder", True, "/dev_hdd0/GAMES/BLES02258"),
        ("NPUB12345", "Digital Game", None, "hdd", True, "/dev_hdd0/game/NPUB12345"),
        # disc (ISO, APP_VER 01.01) merged with the HDD patch (01.02): max version, disc path
        (
            "BLUS30443",
            "Disc Game",
            "01.02",
            "iso",
            True,
            "/dev_hdd0/PS3ISO/Disc Game [BLUS30443].iso",
        ),
        ("BLES01234", "My Game", "01.00", "games_folder", True, "/dev_hdd0/GAMES/My Game"),
        # junk ISO: title id from the file name, no version; scan keeps the name stem as title
        (
            "BCUS98114",
            "Some Game",
            None,
            "iso",
            True,
            "/dev_hdd0/PS3ISO/Some Game [BCUS98114].iso",
        ),
    ]
