import threading

from ps3gud.adapters.http_downloader import HttpDownloader
from ps3gud.domain.models import Patch, QueueFinished, TaskFailed, TaskFinished, TaskSkipped
from ps3gud.domain.settings import DEFAULTS
from ps3gud.usecases.download_queue import DownloadQueue
from tests.adapters.test_http_downloader import FakeSession


def patch(pkg, v="01.01", tid="BCUS98114"):
    data, sha = pkg
    return Patch(tid, v, len(data), sha, f"http://x/{v}.pkg")


def cfg(tmp_path, **kw):
    return {**DEFAULTS, "dldir": str(tmp_path / "dl"), "storageThresholdNew": 0, **kw}


def test_queue_ordering_and_dedupe(pkg):
    q = DownloadQueue(HttpDownloader(session=FakeSession(b"")))
    assert q.add(patch(pkg, "1")) and q.add(patch(pkg, "2")) and q.add(patch(pkg, "3"))
    assert q.add(patch(pkg, "2")) is None
    q.move_up("BCUS98114-3")
    q.move_down("BCUS98114-1")
    assert [t.patch.version for t in q.tasks] == ["3", "1", "2"]
    q.remove("BCUS98114-2")
    assert len(q) == 2 and q.total_size() == 2 * len(pkg[0])


def test_run_downloads_then_skips(tmp_path, pkg):
    data, _ = pkg
    c = cfg(tmp_path)
    q = DownloadQueue(HttpDownloader(session=FakeSession(data)), lambda: c)
    q.add(patch(pkg), "My Game")
    ev = []
    res = q.run(ev.append)
    assert (res.finished, res.skipped, res.failed) == (1, 0, 0) and len(q) == 0
    fin = [e for e in ev if isinstance(e, TaskFinished)][0]
    assert fin.path == tmp_path / "dl" / "My Game_[BCUS98114]" / "My Game_[BCUS98114]_01.01.pkg"
    assert fin.path.read_bytes() == data
    # second run: already downloaded + verified
    q.add(patch(pkg), "My Game")
    ev.clear()
    res = q.run(ev.append)
    assert res.skipped == 1 and any(isinstance(e, TaskSkipped) for e in ev)


def test_bad_checksum_fails_and_stays_queued(tmp_path, pkg):
    data, _ = pkg
    c = cfg(tmp_path)
    q = DownloadQueue(HttpDownloader(session=FakeSession(data)), lambda: c)
    p = patch(pkg)
    q.add(Patch(p.title_id, p.version, p.size, "0" * 40, p.url), "G")
    ev = []
    res = q.run(ev.append)
    assert res.failed == 1 and len(q) == 1
    assert [e for e in ev if isinstance(e, TaskFailed)][0].reason == "verify"


def test_cancel(tmp_path, pkg):
    c = cfg(tmp_path)
    q = DownloadQueue(HttpDownloader(session=FakeSession(pkg[0])), lambda: c)
    q.add(patch(pkg), "G")
    cancel = threading.Event()
    cancel.set()
    res = q.run(cancel=cancel)
    assert isinstance(res, QueueFinished) and res.cancelled and len(q) == 1


def test_threshold_blocks(tmp_path, pkg):
    c = cfg(tmp_path, storageThresholdNew=10**9)
    q = DownloadQueue(HttpDownloader(session=FakeSession(pkg[0])), lambda: c)
    q.add(patch(pkg), "G")
    ev = []
    q.run(ev.append)
    assert [e for e in ev if isinstance(e, TaskFailed)][0].reason == "threshold"


def test_no_rename_uses_url_basename(tmp_path, pkg):
    c = cfg(tmp_path, rename_pkgs=False)
    q = DownloadQueue(HttpDownloader(session=FakeSession(b"")), lambda: c)
    t = q.add(patch(pkg), "G")
    assert q.destination(t).name == "01.01.pkg"


def test_export_jdownloader(tmp_path, pkg):
    q = DownloadQueue(HttpDownloader(session=FakeSession(b"")), lambda: cfg(tmp_path))
    q.add(patch(pkg), "My Game")
    out = tmp_path / "e.txt"
    q.export_jdownloader(out)
    txt = out.read_text()
    assert (
        txt.startswith("My Game [BCUS98114]:") and "#folder=My%20Game_%5BBCUS98114%5D#name=" in txt
    )
