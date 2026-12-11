from __future__ import annotations

import json

import pytest

from ps3gud.adapters.titledb_json import JsonTitleDB
from ps3gud.domain.models import Patch, TitleUpdates
from ps3gud.ports.errors import UpdateSourceError
from ps3gud.ui.viewmodels.main_vm import MainViewModel

TIMEOUT = 5000
DB = [
    {"id": "BCUS98114", "name": "Uncharted"},
    {"id": "BCES00100", "name": "Uncharted"},
    {"id": "BLUS30443", "name": "Uncharted 2"},
    {"id": "BLES00001", "name": "Other Game"},
]


class PerIdCheck:
    """Fake update source: every title ID has one patch, some IDs are missing."""

    TITLES = {"BCUS98114": "Uncharted", "BCES00100": "Uncharted", "BLUS30443": "Uncharted 2"}

    def __init__(self, missing=(), failing=()):
        self.missing = set(missing)
        self.failing = set(failing)
        self.calls: list[str] = []

    def for_title_id(self, tid):
        self.calls.append(tid)
        if tid in self.failing:
            raise UpdateSourceError("down")
        if tid in self.missing:
            return None
        return TitleUpdates(
            tid,
            self.TITLES.get(tid, ""),
            [Patch(tid, "01.01", 10, "0" * 40, f"http://x/{tid}.pkg")],
        )


@pytest.fixture
def titledb(tmp_path):
    bundled = tmp_path / "bundled.json"
    bundled.write_text(json.dumps({"version": 1, "db": DB}), encoding="utf8")
    return JsonTitleDB(tmp_path / "user" / "titledb.json", bundled, auto_update=False)


def make_vm(titledb, check=None, cfg=None):
    added: list[tuple[Patch, str]] = []
    vm = MainViewModel(
        check or PerIdCheck(),
        lambda p, t: added.append((p, t)) or True,
        cfg or {},
        titledb=titledb,
    )
    return vm, added


def wait_results(qtbot, vm, action):
    with qtbot.waitSignal(vm.resultsChanged, timeout=TIMEOUT):
        action()


def test_typing_emits_debounced_suggestions(qtbot, titledb):
    vm, _ = make_vm(titledb)
    emitted = []
    vm.suggestionsChanged.connect(emitted.append)
    vm.query_changed("unch")
    vm.query_changed("uncha")
    vm.query_changed("uncharted")
    assert emitted == []  # still inside the debounce window
    with qtbot.waitSignal(vm.suggestionsChanged, timeout=TIMEOUT):
        pass
    assert len(emitted) == 1
    assert [tid for tid, _ in emitted[0]] == ["BCUS98114", "BCES00100", "BLUS30443"]


def test_title_id_and_empty_text_give_no_suggestions(qtbot, titledb):
    vm, _ = make_vm(titledb)
    emitted = []
    vm.suggestionsChanged.connect(emitted.append)
    vm.query_changed("BCUS98114")
    vm.query_changed("   ")
    assert emitted == [[], []]


def test_name_search_checks_every_matching_title(qtbot, titledb):
    check = PerIdCheck()
    vm, _ = make_vm(titledb, check)
    wait_results(qtbot, vm, lambda: vm.search("uncharted"))
    assert sorted(check.calls) == ["BCES00100", "BCUS98114", "BLUS30443"]
    assert len(vm.results) == 3
    assert {p.title_id for p in vm.patches} == {"BCES00100", "BCUS98114", "BLUS30443"}
    assert vm.query == "uncharted"


def test_name_search_skips_missing_and_failing_ids(qtbot, titledb):
    check = PerIdCheck(missing={"BCES00100"}, failing={"BLUS30443"})
    vm, _ = make_vm(titledb, check)
    wait_results(qtbot, vm, lambda: vm.search("uncharted"))
    assert [r.title_id for r in vm.results] == ["BCUS98114"]


def test_name_search_all_unavailable_is_nonfatal(qtbot, titledb):
    vm, _ = make_vm(titledb, PerIdCheck(failing={"BCUS98114", "BCES00100", "BLUS30443"}))
    errors = []
    vm.error.connect(errors.append)
    wait_results(qtbot, vm, lambda: vm.search("uncharted"))
    assert vm.results == [] and errors


def test_title_id_search_still_single_lookup(qtbot, titledb):
    check = PerIdCheck()
    vm, _ = make_vm(titledb, check)
    wait_results(qtbot, vm, lambda: vm.search("bcus-98114"))
    assert check.calls == ["BCUS98114"]
    assert vm.title_id == "BCUS98114"


def test_no_match_reports_message_and_clears_results(qtbot, titledb):
    check = PerIdCheck()
    vm, _ = make_vm(titledb, check)
    wait_results(qtbot, vm, lambda: vm.search("uncharted"))
    errors = []
    vm.error.connect(errors.append)
    assert vm.search("zzz nothing") is False
    assert vm.results == [] and check.calls.count("BCUS98114") == 1
    assert errors == ["window_main_search_no_match"]  # no translator in this test


def test_free_text_without_titledb_is_no_match(qtbot):
    vm, _ = make_vm(None)
    errors = []
    vm.error.connect(errors.append)
    assert vm.search("uncharted") is False
    assert errors


def test_pick_uses_typed_query_and_queues_per_title(qtbot, titledb):
    vm, added = make_vm(titledb, cfg={"add_all_updates_to_queue_automatically": True})
    vm.query_changed("uncharted")  # what the user typed; the dropdown row is picked next
    wait_results(qtbot, vm, lambda: vm.search(vm.typed_query))
    assert len(added) == 3
    titles = {p.title_id: t for p, t in added}
    assert titles == {
        "BCUS98114": "Uncharted",
        "BCES00100": "Uncharted",
        "BLUS30443": "Uncharted 2",
    }


def test_queue_patches_uses_each_patch_title(qtbot, titledb):
    vm, added = make_vm(titledb)
    wait_results(qtbot, vm, lambda: vm.search("uncharted"))
    vm.queue_patches(vm.patches)
    assert {t for _, t in added} == {"Uncharted", "Uncharted 2"}


def test_wait_stops_pending_suggestions(qtbot, titledb):
    vm, _ = make_vm(titledb)
    emitted = []
    vm.suggestionsChanged.connect(emitted.append)
    vm.query_changed("uncharted")
    vm.wait()
    assert not vm._suggest_timer.isActive() and emitted == []
