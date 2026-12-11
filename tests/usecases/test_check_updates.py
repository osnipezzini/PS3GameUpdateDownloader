import pytest

from ps3gud.domain.models import InstalledGame, Patch, TitleUpdates
from ps3gud.ports.errors import UpdateSourceError
from ps3gud.usecases.check_updates import CheckUpdates, UnknownTitleIdError, newer_patches


def make_patch(v, tid="BCUS98114"):
    return Patch(tid, v, 10, "s", f"http://x/{v}")


class Src:
    def __init__(self, data=None, fail=()):
        self.data, self.fail = data or {}, set(fail)

    def fetch(self, tid):
        if tid in self.fail:
            raise UpdateSourceError("net")
        if tid not in self.data:
            return None
        return TitleUpdates(tid, "", list(self.data[tid]))


class DB:
    version = 1
    names = {"BCUS98114": "Known"}

    def get_name(self, t):
        return self.names.get(t)

    def contains(self, t):
        return t in self.names

    def search(self, q, limit=50):
        return []

    def refresh(self):
        return False


def game(v, tid="BCUS98114"):
    return InstalledGame(tid, "Local", v, "hdd", "/p")


def test_filter():
    ps = [make_patch("01.00"), make_patch("01.05"), make_patch("02.00")]
    assert [p.version for p in newer_patches(ps, "01.05")] == ["02.00"]
    assert len(newer_patches(ps, None)) == 3
    assert [p.version for p in newer_patches(ps, "01.00")] == ["01.05", "02.00"]
    assert newer_patches(ps, "09.99") == []
    assert len(newer_patches([make_patch("weird")], "01.00")) == 1  # unparsable kept


def test_for_game():
    cu = CheckUpdates(Src({"BCUS98114": [make_patch("01.00"), make_patch("01.05")]}), DB())
    r = cu.for_game(game("01.00"))
    assert [p.version for p in r.patches] == ["01.05"] and r.title == "Known"
    assert cu.for_game(game("01.00", "NOPE00000")) is None


def test_for_title_id_requires_known():
    cu = CheckUpdates(Src({"BCUS98114": [make_patch("01.00")]}), DB())
    assert len(cu.for_title_id("bcus-98114").patches) == 1
    with pytest.raises(UnknownTitleIdError):
        cu.for_title_id("ZZZZ00000")


def test_for_games_filters_and_skips_failures():
    src = Src(
        {"BCUS98114": [make_patch("01.05")], "BLUS00001": [make_patch("01.10", "BLUS00001")]},
        fail={"BLES00002"},
    )
    cu = CheckUpdates(src, DB())
    progress = []
    games = [game("01.05"), game("01.00", "BLUS00001"), game(None, "BLES00002")]
    res = cu.for_games(games, lambda d, t, g: progress.append(d))
    assert [r.title_id for r in res] == ["BLUS00001"]
    assert sorted(progress) == [1, 2, 3]
