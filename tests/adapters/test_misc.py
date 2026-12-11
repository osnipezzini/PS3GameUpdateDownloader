import json

import pytest
import requests

from ps3gud.adapters.rpcs3 import Rpcs3GameSource
from ps3gud.adapters.titledb_json import JsonTitleDB
from ps3gud.adapters.webman_http import WebmanHttp
from ps3gud.domain.sfo import build_sfo
from ps3gud.i18n import Loc
from ps3gud.ports.errors import ConsolePowerError
from ps3gud.usecases.console_power import ConsolePowerControl


def test_titledb(tmp_path):
    bundled = tmp_path / "b.json"
    bundled.write_text(json.dumps({"version": 3, "db": [{"id": "BCUS98114", "name": "Foo Game"}]}))
    db = JsonTitleDB(tmp_path / "u" / "t.json", bundled)
    assert db.version == 3 and db.get_name("bcus-98114") == "Foo Game"
    assert db.contains("BCUS98114") and not db.contains("X")
    assert db.search("foo") == [("BCUS98114", "Foo Game")]


def test_rpcs3(tmp_path):
    game = tmp_path / "g"
    game.mkdir()
    (game / "PARAM.SFO").write_bytes(
        build_sfo({"TITLE_ID": "BLUS30443", "TITLE": "T", "CATEGORY": "DG", "APP_VER": "01.00"})
    )
    yml = tmp_path / "games.yml"
    yml.write_text(f"BLUS30443: {game}/\nBCES00001: /nonexistent/\n")
    games = {g.title_id: g for g in Rpcs3GameSource(yml).list_games()}
    assert games["BLUS30443"].installed_version == "01.00" and games["BLUS30443"].source == "rpcs3"
    assert games["BCES00001"].installed_version is None


def test_webman_install_url():
    w = WebmanHttp("192.168.1.5")
    assert (
        w.install_url("/dev_hdd0/packages/A [B].pkg")
        == "http://192.168.1.5/install.ps3/dev_hdd0/packages/A%20%5BB%5D.pkg"
    )


def test_loc():
    loc = Loc()
    assert loc.language == "en" and len(loc.languages) >= 8
    assert loc.get("nonexistent_key") == 'ERROR "nonexistent_key"'
    assert loc.get("window_main_progress_label", [1, "a", "b", "c", "d"])
    assert loc.set_language("de")


# ---- webMAN power / install URLs -------------------------------------------------------------


class _Sess:
    def __init__(self, exc=None):
        self.urls, self.exc = [], exc

    def get(self, url, timeout=None):
        self.urls.append((url, timeout))
        if self.exc:
            raise self.exc


def test_install_url_variants():
    w = WebmanHttp("h")
    assert (
        w.install_url("/dev_hdd0/packages/a.pkg", keep=True)
        == "http://h/install_ps3/dev_hdd0/packages/a.pkg"
    )
    assert (
        w.install_url("/dev_hdd0/packages/a.pkg", keep=False)
        == "http://h/install.ps3/dev_hdd0/packages/a.pkg"
    )


@pytest.mark.parametrize(
    "mode, path",
    [
        ("restart", "/restart.ps3"),
        ("soft", "/reboot.ps3?soft"),
        ("quick", "/reboot.ps3?quick"),
        ("hard", "/reboot.ps3?hard"),
    ],
)
def test_power_urls(mode, path):
    s = _Sess()
    ConsolePowerControl(WebmanHttp("h", session=s)).restart(mode)
    assert s.urls[0][0] == "http://h" + path
    assert s.urls[0][1][1] <= 5  # short read timeout
    ConsolePowerControl(WebmanHttp("h", session=s)).shutdown()
    assert s.urls[1][0] == "http://h/shutdown.ps3"
    ConsolePowerControl(WebmanHttp("h", session=s)).hard_reboot()
    assert s.urls[2][0] == "http://h/reboot.ps3?hard"


def test_power_timeout_and_reset_count_as_sent_but_unreachable_fails():
    WebmanHttp("h", session=_Sess(requests.exceptions.ReadTimeout())).shutdown()
    WebmanHttp(
        "h", session=_Sess(requests.exceptions.ConnectionError("Connection aborted"))
    ).restart("hard")
    with pytest.raises(ConsolePowerError):
        WebmanHttp("h", session=_Sess(requests.exceptions.ConnectTimeout())).shutdown()
    with pytest.raises(ConsolePowerError):
        WebmanHttp(
            "h", session=_Sess(requests.exceptions.ConnectionError("Connection refused"))
        ).shutdown()
    with pytest.raises(ValueError):
        ConsolePowerControl(WebmanHttp("h", session=_Sess())).restart("nope")
