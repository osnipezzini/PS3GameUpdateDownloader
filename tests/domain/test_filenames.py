import pytest

from ps3gud.domain.filenames import title_id_from_name


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("BLUS30443", "BLUS30443"),
        ("BLES-01234.iso", "BLES01234"),
        ("Game Name [BCUS98114].iso", "BCUS98114"),
        ("NPUB_30001 Some Game.pkg", "NPUB30001"),
        ("blus30443.iso", "BLUS30443"),
        ("Game BLUS 30443 (USA).iso", "BLUS30443"),
    ],
)
def test_extracts_title_id(name, expected):
    assert title_id_from_name(name) == expected


@pytest.mark.parametrize("name", ["random.iso", "ABCD12345", "BLUS1234", "", "Game 2024.iso"])
def test_no_title_id_returns_none(name):
    assert title_id_from_name(name) is None
