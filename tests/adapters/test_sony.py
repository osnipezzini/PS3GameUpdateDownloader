import pytest
import requests

from ps3gud.adapters.sony import SonyUpdateSource, parse_ver_xml, ver_xml_url
from ps3gud.ports.errors import UpdateSourceError
from tests.adapters.fixtures import VER_XML


class FakeResp:
    def __init__(self, content=b"", status=200):
        self.content, self.status_code = content, status


class FakeSession:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.calls = resp, exc, []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        if self.exc:
            raise self.exc
        return self.resp


def test_parse_xml():
    res = parse_ver_xml(VER_XML, "BCUS98114")
    assert [p.version for p in res.patches] == ["01.01", "01.02"]
    assert res.patches[0].size == 1000 and res.patches[0].sha1 == "aa11"
    assert res.patches[0].ps3_system_ver == "03.4100"
    assert res.patches[1].ps3_system_ver == "1.1000"  # fallback
    assert res.title == "Test Game"


def test_parse_xml_wrong_titleid_gives_no_patches():
    assert parse_ver_xml(VER_XML, "BLUS00000").patches == []


def test_fetch_ok_url_and_verify():
    s = FakeSession(FakeResp(VER_XML))
    src = SonyUpdateSource(bypass_ssl=False, session=s, pem_file="x.pem")
    res = src.fetch("bcus-98114")
    assert res.title_id == "BCUS98114" and len(res.patches) == 2
    url, kw = s.calls[0]
    assert (
        url
        == "https://a0.ww.np.dl.playstation.net/tpl/np/BCUS98114/BCUS98114-ver.xml"
        == ver_xml_url("BCUS98114")
    )
    assert kw["verify"] == "x.pem"


def test_fetch_bypass_ssl_disables_verify():
    s = FakeSession(FakeResp(VER_XML))
    SonyUpdateSource(bypass_ssl=True, session=s).fetch("BCUS98114")
    assert s.calls[0][1]["verify"] is False


def test_fetch_empty_and_404_return_none():
    assert SonyUpdateSource(session=FakeSession(FakeResp(b""))).fetch("BCAS20074") is None
    assert SonyUpdateSource(session=FakeSession(FakeResp(b"<html/>", 404))).fetch("X") is None


def test_fetch_errors():
    with pytest.raises(UpdateSourceError) as e:
        SonyUpdateSource(
            session=FakeSession(exc=requests.exceptions.ConnectionError("down"))
        ).fetch("A")
    assert e.value.kind == "network"
    with pytest.raises(UpdateSourceError) as e:
        SonyUpdateSource(session=FakeSession(FakeResp(b"<broken"))).fetch("A")
    assert e.value.kind == "parse"
