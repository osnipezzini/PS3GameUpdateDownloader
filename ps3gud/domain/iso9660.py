"""Locate files inside an ISO9660 image using only random-access reads.

The caller supplies ``read(offset, length) -> bytes``. Each directory level
costs one read, so looking up ``PS3_GAME/PARAM.SFO`` takes three reads
(PVD, root directory, PS3_GAME directory).
"""

from __future__ import annotations

import struct
from collections.abc import Callable

ReadFn = Callable[[int, int], bytes]

SECTOR_SIZE = 2048
PVD_OFFSET = 16 * SECTOR_SIZE
PARAM_SFO_PATH = "PS3_GAME/PARAM.SFO"

_ROOT_RECORD_OFFSET = 156
_ROOT_RECORD_LEN = 34
_FLAG_DIRECTORY = 0x02
_MIN_RECORD_LEN = 33


def _read_directory(read: ReadFn, extent: int, size: int) -> list[tuple[str, int, int, int]]:
    """Return ``(name, flags, extent, size)`` for each record in a directory."""
    if size <= 0:
        return []
    buf = read(extent * SECTOR_SIZE, size)
    records: list[tuple[str, int, int, int]] = []
    pos = 0
    while pos < len(buf):
        rec_len = buf[pos]
        if rec_len == 0:
            # Records never span sectors; zero padding skips to the next sector.
            pos = (pos // SECTOR_SIZE + 1) * SECTOR_SIZE
            continue
        if rec_len < _MIN_RECORD_LEN or pos + rec_len > len(buf):
            break  # malformed or truncated directory: stop scanning
        rec_extent = struct.unpack_from("<I", buf, pos + 2)[0]
        rec_size = struct.unpack_from("<I", buf, pos + 10)[0]
        flags = buf[pos + 25]
        name_len = buf[pos + 32]
        raw_name = buf[pos + 33 : pos + 33 + name_len]
        name = raw_name.decode("ascii", errors="replace")
        records.append((name, flags, rec_extent, rec_size))
        pos += rec_len
    return records


def _normalise_name(name: str) -> str:
    """Drop the ISO9660 ``;version`` suffix and upper-case for comparison."""
    base, sep, _version = name.partition(";")
    return (base if sep else name).upper()


def find_file(read: ReadFn, path: str) -> tuple[int, int] | None:
    """Locate a file in the ISO and return ``(byte_offset, size)``.

    ``path`` uses ``/`` separators and is matched case-insensitively.
    Returns None if the image is not ISO9660, the path does not exist, or
    the final component is a directory.
    """
    parts = [part for part in path.split("/") if part]
    if not parts:
        return None

    pvd = read(PVD_OFFSET, SECTOR_SIZE)
    if len(pvd) < SECTOR_SIZE or pvd[0] != 1 or pvd[1:6] != b"CD001":
        return None
    root = pvd[_ROOT_RECORD_OFFSET : _ROOT_RECORD_OFFSET + _ROOT_RECORD_LEN]
    extent = struct.unpack_from("<I", root, 2)[0]
    size = struct.unpack_from("<I", root, 10)[0]

    for depth, part in enumerate(parts):
        wanted = part.upper()
        match: tuple[int, int, int] | None = None
        for name, flags, rec_extent, rec_size in _read_directory(read, extent, size):
            if _normalise_name(name) == wanted:
                match = (flags, rec_extent, rec_size)
                break
        if match is None:
            return None
        flags, extent, size = match
        is_dir = bool(flags & _FLAG_DIRECTORY)
        if depth == len(parts) - 1:
            if is_dir:
                return None
            return extent * SECTOR_SIZE, size
        if not is_dir:
            return None
    return None


def read_param_sfo(read: ReadFn) -> bytes | None:
    """Return the raw bytes of ``PS3_GAME/PARAM.SFO``, or None if unavailable."""
    location = find_file(read, PARAM_SFO_PATH)
    if location is None:
        return None
    offset, size = location
    return read(offset, size)
