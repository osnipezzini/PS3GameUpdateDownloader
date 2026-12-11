"""PARAM.SFO parser and writer (PS3 key/value metadata format)."""

from __future__ import annotations

import struct
from dataclasses import dataclass

_MAGIC = b"\x00PSF"
_VERSION = 0x0101
_HEADER = struct.Struct("<4sIIII")  # magic, version, key_start, data_start, count
_INDEX = struct.Struct("<HHIII")  # key_off, fmt, data_len, data_max_len, data_off

_FMT_UTF8_SPECIAL = 0x0004
_FMT_UTF8 = 0x0204
_FMT_INT32 = 0x0404


class SfoError(ValueError):
    """Raised when PARAM.SFO data is malformed or missing required fields."""


@dataclass(frozen=True)
class SfoInfo:
    title_id: str
    title: str
    category: str
    app_ver: str | None
    version: str | None


def _read_cstr(data: bytes, offset: int) -> str:
    if offset >= len(data):
        raise SfoError("key offset out of range")
    end = data.find(b"\x00", offset)
    if end < 0:
        raise SfoError("unterminated key string")
    try:
        return data[offset:end].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SfoError("key is not valid UTF-8") from exc


def parse_sfo(data: bytes) -> dict[str, str | int]:
    """Parse PARAM.SFO bytes into a mapping of key to str or int value.

    String values have trailing NUL bytes removed.
    """
    if len(data) < _HEADER.size:
        raise SfoError("truncated PARAM.SFO header")
    magic, _version, key_start, data_start, count = _HEADER.unpack_from(data, 0)
    if magic != _MAGIC:
        raise SfoError("bad PARAM.SFO magic")
    index_end = _HEADER.size + count * _INDEX.size
    if index_end > len(data):
        raise SfoError("truncated PARAM.SFO index table")

    result: dict[str, str | int] = {}
    for i in range(count):
        key_off, fmt, length, _max_len, data_off = _INDEX.unpack_from(
            data, _HEADER.size + i * _INDEX.size
        )
        key = _read_cstr(data, key_start + key_off)
        start = data_start + data_off
        end = start + length
        if end > len(data):
            raise SfoError(f"truncated data for key {key!r}")
        raw = data[start:end]
        if fmt in (_FMT_UTF8_SPECIAL, _FMT_UTF8):
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise SfoError(f"value for {key!r} is not valid UTF-8") from exc
            result[key] = text.rstrip("\x00")
        elif fmt == _FMT_INT32:
            if length != 4:
                raise SfoError(f"integer value for {key!r} has length {length}")
            result[key] = struct.unpack("<i", raw)[0]
        else:
            raise SfoError(f"unknown data format 0x{fmt:04x} for key {key!r}")
    return result


def sfo_info(data: bytes) -> SfoInfo:
    """Extract the commonly used fields from PARAM.SFO bytes."""
    fields = parse_sfo(data)
    if "TITLE_ID" not in fields:
        raise SfoError("PARAM.SFO has no TITLE_ID")

    def opt(key: str) -> str | None:
        return str(fields[key]) if key in fields else None

    return SfoInfo(
        title_id=str(fields["TITLE_ID"]),
        title=str(fields.get("TITLE", "")),
        category=str(fields.get("CATEGORY", "")),
        app_ver=opt("APP_VER"),
        version=opt("VERSION"),
    )


def _pad4(buf: bytearray) -> None:
    while len(buf) % 4:
        buf.append(0)


def build_sfo(entries: dict[str, str | int]) -> bytes:
    """Serialise a mapping into PARAM.SFO bytes (inverse of ``parse_sfo``).

    Keys are written in sorted order, as the PS3 tooling does. Strings use
    format 0x0204 (NUL-terminated UTF-8) and ints use 0x0404 (int32 LE).
    """
    keys = sorted(entries)
    count = len(keys)

    key_table = bytearray()
    key_offsets: list[int] = []
    for key in keys:
        key_offsets.append(len(key_table))
        key_table += key.encode("utf-8") + b"\x00"
    _pad4(key_table)

    key_start = _HEADER.size + count * _INDEX.size
    data_start = key_start + len(key_table)

    data_table = bytearray()
    index = bytearray()
    for key, key_off in zip(keys, key_offsets, strict=True):
        value = entries[key]
        if isinstance(value, int):
            try:
                raw = struct.pack("<i", value)
            except struct.error as exc:
                raise ValueError(f"integer for {key!r} out of int32 range") from exc
            fmt = _FMT_INT32
        else:
            raw = value.encode("utf-8") + b"\x00"
            fmt = _FMT_UTF8
        data_off = len(data_table)
        data_table += raw
        _pad4(data_table)
        index += _INDEX.pack(key_off, fmt, len(raw), len(raw), data_off)

    header = _HEADER.pack(_MAGIC, _VERSION, key_start, data_start, count)
    return bytes(header) + bytes(index) + bytes(key_table) + bytes(data_table)
