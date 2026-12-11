import struct

from ps3gud.domain.sfo import build_sfo
from ps3gud.usecases.scan_console import ScanConsole
from tests.usecases.fakes import FakeConsoleFS


def sfo(tid, title, cat, app_ver=None, version=None):
    e = {"TITLE_ID": tid, "TITLE": title, "CATEGORY": cat}
    if app_ver:
        e["APP_VER"] = app_ver
    if version:
        e["VERSION"] = version
    return build_sfo(e)


def make_iso(sfo_bytes: bytes) -> bytes:
    """Minimal ISO9660 with PS3_GAME/PARAM.SFO."""
    sector = 2048
    img = bytearray(sector * 24)

    def rec(name: bytes, extent: int, size: int, flags: int) -> bytes:
        n = len(name)
        ln = 33 + n + (1 if n % 2 == 0 else 0)
        r = bytearray(ln)
        r[0] = ln
        struct.pack_into("<I", r, 2, extent)
        struct.pack_into(">I", r, 6, extent)
        struct.pack_into("<I", r, 10, size)
        struct.pack_into(">I", r, 14, size)
        r[25] = flags
        r[32] = n
        r[33 : 33 + n] = name
        return bytes(r)

    root_ext, game_ext, sfo_ext = 18, 19, 20
    root_rec = rec(b"\x00", root_ext, sector, 2)
    img[16 * sector] = 1
    img[16 * sector + 1 : 16 * sector + 6] = b"CD001"
    img[16 * sector + 6] = 1
    img[16 * sector + 156 : 16 * sector + 156 + len(root_rec)] = root_rec
    d = (
        rec(b"\x00", root_ext, sector, 2)
        + rec(b"\x01", root_ext, sector, 2)
        + rec(b"PS3_GAME", game_ext, sector, 2)
    )
    img[root_ext * sector : root_ext * sector + len(d)] = d
    d = (
        rec(b"\x00", game_ext, sector, 2)
        + rec(b"\x01", root_ext, sector, 2)
        + rec(b"PARAM.SFO;1", sfo_ext, len(sfo_bytes), 0)
    )
    img[game_ext * sector : game_ext * sector + len(d)] = d
    img[sfo_ext * sector : sfo_ext * sector + len(sfo_bytes)] = sfo_bytes
    return bytes(img)


def by_id(games):
    return {g.title_id: g for g in games}


def real_console_files() -> dict[str, bytes]:
    g = "/dev_hdd0/game"
    return {
        f"{g}/BLES00410/PARAM.SFO": sfo("BLES00410", "Sacred 2", "GD", "01.04"),  # orphan patch
        f"{g}/PS3XPLOIT/PARAM.SFO": sfo("PS3XPLOIT", "PS3Xploit", "GD", "99.99"),  # homebrew
        f"{g}/NPIA00025/PARAM.SFO": sfo("NPIA00025", "Store", "SF", "01.28"),
        f"{g}/ZUKOSTORE/PARAM.SFO": sfo("ZUKOSTORE", "Zuko", "GD", "04.70"),
        f"{g}/NPUP10028/PARAM.SFO": sfo("NPUP10028", "YouTube", "AT", "03.03"),
        f"{g}/BLUS30991/PARAM.SFO": sfo("BLUS30991", "AC III", "GD", "02.04"),  # orphan patch
        f"{g}/UPDWEBMOD/PARAM.SFO": sfo("UPDWEBMOD", "WebMOD", "HG", "01.00"),
        f"{g}/NPUB30668/PARAM.SFO": sfo("NPUB30668", "PSN Game", "HG", "01.07"),
        f"{g}/BLUS31156_install/PARAM.SFO": sfo("BLUS31156", "GTA V", "GD"),  # install data
        f"{g}/BLUS31156/PARAM.SFO": sfo("BLUS31156", "GTA V", "GD", "01.27"),  # patch
        f"{g}/BCUS98232-DATA/PARAM.SFO": sfo("BCUS98232", "Data", "GD"),
        f"{g}/NPUP00030/PARAM.SFO": sfo("NPUP00030", "Netflix", "AV", "01.00"),
        f"{g}/NPUP00030CACHE/PARAM.SFO": sfo("NPUP00030", "Netflix", "GD"),
        f"{g}/BCUS98296/PARAM.SFO": sfo("BCUS99247", "GT6 data", "GD"),  # folder != id
        f"{g}/BCUS98174DATA2/PARAM.SFO": sfo("NPUA80960", "Data2", "GD"),
        f"{g}/NPUB31419/PARAM.SFO": sfo("NPUB31419", "Minecraft", "HG", "01.84"),
        f"{g}/NPUB31862/PARAM.SFO": sfo("NPUB31862", "FIFA 18", "HG", "01.03"),
        f"{g}/NPEB02222/PARAM.SFO": sfo("NPEB02222", "Spotify", "AM", "01.00"),
        f"{g}/IRISMAN00/PARAM.SFO": sfo("IRISMAN00", "IRISMAN", "HG", "01.00"),
        "/dev_hdd0/PS3ISO/gta.iso": make_iso(sfo("BLUS31010", "Disc A", "DG", "01.00")),
        "/dev_hdd0/PS3ISO/gt6.iso": make_iso(sfo("BCUS99247", "GT6", "DG", "01.00")),
        "/dev_hdd0/PS3ISO/zelda.iso": make_iso(sfo("BCES00510", "Disc C", "DG", "01.00", "01.03")),
        # GAMES folder without PARAM.SFO
        "/dev_hdd0/GAMES/BLES02258/PS3_GAME/PS3GAME.INI": b"x",
        "/dev_hdd0/GAMES/BLES02258/PS3_GAME/USRDIR/EBOOT.BIN": b"x",
    }


def test_real_console_scan_result():
    games = ScanConsole(FakeConsoleFS(real_console_files())).list_games()
    got = sorted((g.title_id, g.source, g.installed_version, g.base_present) for g in games)
    assert got == sorted(
        [
            ("BCES00510", "iso", "01.00", True),  # VERSION 01.03 ignored
            ("BCUS99247", "iso", "01.00", True),  # GT6: data folder named BCUS98296 ignored
            ("BLES00410", "patch_only", "01.04", False),
            ("BLES02258", "games_folder", None, True),
            ("BLUS30991", "patch_only", "02.04", False),
            ("BLUS31010", "iso", "01.00", True),
            ("BLUS31156", "patch_only", "01.27", False),
            ("NPUB30668", "hdd", "01.07", True),
            ("NPUB31419", "hdd", "01.84", True),
            ("NPUB31862", "hdd", "01.03", True),
        ]
    )
    by = by_id(games)
    assert by["BLES02258"].title == "BLES02258"


def test_patch_plus_iso_merges_to_max_version_and_disc_in_drive():
    files = {
        "/dev_hdd0/game/BLUS31010/PARAM.SFO": sfo("BLUS31010", "Game", "GD", "01.05"),
        "/dev_hdd0/PS3ISO/g.iso": make_iso(sfo("BLUS31010", "Game", "DG", "01.00")),
        "/dev_bdvd/PS3_GAME/PARAM.SFO": sfo("BCES00510", "Disc", "DG", "01.00", "01.03"),
    }
    games = by_id(ScanConsole(FakeConsoleFS(files)).list_games())
    g = games["BLUS31010"]
    assert (g.source, g.installed_version, g.base_present) == ("iso", "01.05", True)
    d = games["BCES00510"]
    assert (d.source, d.installed_version, d.base_present) == ("disc", "01.00", True)
    assert len(games) == 2


def test_scan_all_sources_and_merge():
    files = {
        "/dev_hdd0/GAMES/Foo/PS3_GAME/PARAM.SFO": sfo("BLUS30001", "Foo", "DG", "01.00"),
        "/dev_hdd0/game/BLUS30001/PARAM.SFO": sfo("BLUS30001", "Foo", "GD", "01.05"),
        "/dev_hdd0/game/NPUB30002/PARAM.SFO": sfo("NPUB30002", "Digital", "HG", "01.02"),
        "/dev_hdd0/game/BLUS30001-AUTOSAVE/PARAM.SFO": sfo("BLUS30001", "Save", "SD"),
        "/dev_hdd0/game/BCES00003/PARAM.SFO": sfo("BCES00003", "WrongCat", "AP"),
        "/dev_usb001/GAMES/Bar/PS3_GAME/PARAM.SFO": sfo("BCES30004", "Bar", "DG", None, "01.10"),
        "/dev_hdd0/PS3ISO/baz.iso": make_iso(sfo("BLES30005", "Baz", "DG", "01.03")),
        "/dev_usb000/PS3ISO/Qux [BCUS98114].iso": b"\0" * 4096,
        "/dev_hdd0/PS3ISO/readme.txt": b"hi",
    }
    events = []
    games = by_id(ScanConsole(FakeConsoleFS(files), events.append).list_games())

    foo = games["BLUS30001"]
    assert foo.installed_version == "01.05" and foo.source == "games_folder"
    assert foo.path == "/dev_hdd0/GAMES/Foo" and foo.base_present
    assert games["NPUB30002"].source == "hdd" and games["NPUB30002"].installed_version == "01.02"
    assert "BCES00003" not in games
    assert games["BCES30004"].installed_version is None  # SFO VERSION is not the app version
    assert games["BLES30005"].source == "iso" and games["BLES30005"].installed_version == "01.03"
    assert games["BLES30005"].title == "Baz"
    q = games["BCUS98114"]
    assert q.source == "iso" and q.installed_version is None and "Qux" in q.title
    assert len(games) == 5
    assert events and events[0].message


def test_missing_dirs_and_empty_console():
    assert ScanConsole(FakeConsoleFS()).list_games() == []


def test_iso_title_id_unknown_is_skipped():
    fs = FakeConsoleFS({"/dev_hdd0/PS3ISO/mystery.iso": b"\0" * 100})
    assert ScanConsole(fs).list_games() == []


def test_connection_error_propagates():
    import pytest

    from ps3gud.ports.errors import ConsoleConnectionError

    fs = FakeConsoleFS({"/dev_hdd0/game/NPUB30002/PARAM.SFO": b""})
    fs.fail_listing.add("/dev_hdd0/game")
    with pytest.raises(ConsoleConnectionError):
        ScanConsole(fs).list_games()


def test_bad_sfo_is_skipped():
    fs = FakeConsoleFS({"/dev_hdd0/game/NPUB30002/PARAM.SFO": b"garbage"})
    assert ScanConsole(fs).list_games() == []
