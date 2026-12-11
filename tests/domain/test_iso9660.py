import struct

from ps3gud.domain.iso9660 import SECTOR_SIZE, find_file, read_param_sfo
from ps3gud.domain.sfo import build_sfo, sfo_info

S = SECTOR_SIZE


class CountingReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.calls: list[tuple[int, int]] = []

    def __call__(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return self.data[offset : offset + length]


def _dir_record(name: bytes, extent: int, size: int, is_dir: bool) -> bytes:
    length = 33 + len(name)
    if length % 2:
        length += 1  # records are padded to an even length
    rec = bytearray(length)
    rec[0] = length
    rec[2:10] = struct.pack("<I", extent) + struct.pack(">I", extent)
    rec[10:18] = struct.pack("<I", size) + struct.pack(">I", size)
    rec[25] = 0x02 if is_dir else 0x00
    rec[28:32] = struct.pack("<H", 1) + struct.pack(">H", 1)
    rec[32] = len(name)
    rec[33 : 33 + len(name)] = name
    return bytes(rec)


def _dir_block(self_ext: int, parent_ext: int, children: list[bytes]) -> bytes:
    body = b"".join(
        [
            _dir_record(b"\x00", self_ext, S, True),
            _dir_record(b"\x01", parent_ext, S, True),
            *children,
        ]
    )
    return body + b"\x00" * (-len(body) % S)


def build_iso(sfo: bytes) -> bytes:
    """Minimal ISO9660: PVD @16, root @17, PS3_GAME @18, PARAM.SFO @19."""
    pvd = bytearray(S)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[156:190] = _dir_record(b"\x00", 17, S, True)

    root = _dir_block(17, 17, [_dir_record(b"PS3_GAME", 18, S, True)])
    game = _dir_block(18, 17, [_dir_record(b"PARAM.SFO;1", 19, len(sfo), False)])
    sfo_sectors = sfo + b"\x00" * (-len(sfo) % S)
    return bytes(b"\x00" * (16 * S) + pvd + root + game + sfo_sectors)


def test_find_file_returns_offset_and_size():
    sfo = build_sfo({"TITLE_ID": "BLUS30443", "TITLE": "Game"})
    image = build_iso(sfo)
    reader = CountingReader(image)

    offset, size = find_file(reader, "PS3_GAME/PARAM.SFO")
    assert size == len(sfo)
    assert image[offset : offset + size] == sfo


def test_find_file_is_case_insensitive_and_ignores_version_suffix():
    sfo = build_sfo({"TITLE_ID": "BLUS30443"})
    reader = CountingReader(build_iso(sfo))
    assert find_file(reader, "ps3_game/param.sfo") is not None


def test_find_file_missing_returns_none():
    sfo = build_sfo({"TITLE_ID": "BLUS30443"})
    image = build_iso(sfo)
    assert find_file(CountingReader(image), "PS3_GAME/NOPE.SFO") is None
    assert find_file(CountingReader(image), "NOPE/PARAM.SFO") is None


def test_find_file_directory_is_not_a_file():
    image = build_iso(build_sfo({"TITLE_ID": "BLUS30443"}))
    assert find_file(CountingReader(image), "PS3_GAME") is None


def test_read_param_sfo_returns_bytes():
    sfo = build_sfo({"TITLE_ID": "BLUS30443", "APP_VER": "01.05"})
    reader = CountingReader(build_iso(sfo))

    data = read_param_sfo(reader)
    assert data == sfo
    assert sfo_info(data).app_ver == "01.05"


def test_read_param_sfo_uses_few_reads():
    sfo = build_sfo({"TITLE_ID": "BLUS30443"})
    reader = CountingReader(build_iso(sfo))
    read_param_sfo(reader)
    assert len(reader.calls) <= 6


def test_non_iso_returns_none():
    reader = CountingReader(b"\x00" * (32 * S))
    assert find_file(reader, "PS3_GAME/PARAM.SFO") is None
    assert read_param_sfo(CountingReader(b"\x00" * (32 * S))) is None


def test_short_image_returns_none():
    assert read_param_sfo(CountingReader(b"")) is None
