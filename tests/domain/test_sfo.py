import pytest

from ps3gud.domain.sfo import SfoError, SfoInfo, build_sfo, parse_sfo, sfo_info


def _sample_entries() -> dict[str, str | int]:
    return {
        "TITLE_ID": "BLUS30443",
        "TITLE": "Some Game",
        "CATEGORY": "GD",
        "APP_VER": "01.05",
        "VERSION": "01.00",
        "PARENTAL_LEVEL": 5,
    }


def test_round_trip_strings_and_ints():
    entries = _sample_entries()
    parsed = parse_sfo(build_sfo(entries))
    assert parsed == entries


def test_int_fields_are_parsed_as_int():
    parsed = parse_sfo(build_sfo({"PARENTAL_LEVEL": 7, "TITLE_ID": "BLUS30443"}))
    assert isinstance(parsed["PARENTAL_LEVEL"], int)
    assert parsed["PARENTAL_LEVEL"] == 7


def test_negative_int_round_trip():
    parsed = parse_sfo(build_sfo({"NEG": -2, "TITLE_ID": "BLUS30443"}))
    assert parsed["NEG"] == -2


def test_string_trailing_nuls_are_stripped():
    parsed = parse_sfo(build_sfo({"TITLE": "abc", "TITLE_ID": "BLUS30443"}))
    assert parsed["TITLE"] == "abc"


def test_non_ascii_string_round_trip():
    parsed = parse_sfo(build_sfo({"TITLE": "Pokémon ção", "TITLE_ID": "BLUS30443"}))
    assert parsed["TITLE"] == "Pokémon ção"


def test_sfo_info_extracts_fields():
    info = sfo_info(build_sfo(_sample_entries()))
    assert info == SfoInfo(
        title_id="BLUS30443",
        title="Some Game",
        category="GD",
        app_ver="01.05",
        version="01.00",
    )


def test_sfo_info_optional_fields_default_to_none():
    info = sfo_info(build_sfo({"TITLE_ID": "BLUS30443"}))
    assert info.title == ""
    assert info.category == ""
    assert info.app_ver is None
    assert info.version is None


def test_sfo_info_missing_title_id_raises():
    with pytest.raises(SfoError):
        sfo_info(build_sfo({"TITLE": "No id"}))


def test_bad_magic_raises():
    data = bytearray(build_sfo(_sample_entries()))
    data[0:4] = b"XXXX"
    with pytest.raises(SfoError):
        parse_sfo(bytes(data))


def test_truncated_header_raises():
    data = build_sfo(_sample_entries())
    with pytest.raises(SfoError):
        parse_sfo(data[:10])


def test_truncated_index_raises():
    data = build_sfo(_sample_entries())
    with pytest.raises(SfoError):
        parse_sfo(data[:25])


def test_truncated_data_raises():
    # The int entry sorts last, so its 4 data bytes end the file exactly.
    data = build_sfo({"TITLE_ID": "BLUS30443", "ZZ": 7})
    assert parse_sfo(data)["ZZ"] == 7
    with pytest.raises(SfoError):
        parse_sfo(data[:-1])
