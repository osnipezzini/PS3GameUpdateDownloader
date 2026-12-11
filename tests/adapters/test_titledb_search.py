from __future__ import annotations

import json

import pytest

from ps3gud.adapters.titledb_json import JsonTitleDB, fold_text
from ps3gud.domain.filenames import parse_title_id

ENTRIES = [
    {"id": "BLUS30001", "name": "Zelda Tears"},
    {"id": "BLES00002", "name": "Pokémon Stadium"},
    {"id": "BCUS98114", "name": "Uncharted"},
    {"id": "BLUS30443", "name": "Uncharted 2: Among Thieves"},
    {"id": "BCES00010", "name": "Bluechart Uncharted Tools"},
    {"id": "NPUB30003", "name": "Cutting Edge"},
]


@pytest.fixture
def db(tmp_path):
    bundled = tmp_path / "bundled.json"
    bundled.write_text(json.dumps({"version": 1, "db": ENTRIES}), encoding="utf8")
    return JsonTitleDB(tmp_path / "user" / "titledb.json", bundled, auto_update=False)


def test_fold_text_ignores_case_and_accents():
    assert fold_text("Pokémon") == fold_text("POKEMON") == "pokemon"
    assert fold_text("Ångström") == "angstrom"


def test_search_is_accent_and_case_insensitive(db):
    assert db.search("POKEMON") == [("BLES00002", "Pokémon Stadium")]
    assert db.search("pokémon") == [("BLES00002", "Pokémon Stadium")]


def test_ranking_exact_then_prefix_then_contains(db):
    ids = [tid for tid, _ in db.search("uncharted")]
    # exact name first, then the prefix match, then the substring match
    assert ids == ["BCUS98114", "BLUS30443", "BCES00010"]


def test_ranking_matches_title_id_exactly_first(db):
    assert db.search("bcus98114")[0] == ("BCUS98114", "Uncharted")


def test_search_contains_matches_inside_name(db):
    assert [tid for tid, _ in db.search("edge")] == ["NPUB30003"]


def test_search_respects_limit_and_empty_query(db):
    assert len(db.search("u", limit=2)) == 2
    assert db.search("   ") == []
    assert db.search("no such game") == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("BLUS30443", "BLUS30443"),
        ("blus-30443", "BLUS30443"),
        (" NPUB_30003 ", "NPUB30003"),
        ("Uncharted", None),
        ("Game [BLUS30443]", None),
        ("", None),
    ],
)
def test_parse_title_id_requires_whole_text(text, expected):
    assert parse_title_id(text) == expected
