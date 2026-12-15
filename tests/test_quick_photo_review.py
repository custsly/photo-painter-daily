import csv
import json
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from tools.quick_photo_review import MANIFEST_NAME, PHOTO_NAME, REPORT_NAME, STATE_NAME, QuickReviewServer, main


@pytest.fixture
def volume(tmp_path):
    photo_dir = tmp_path / PHOTO_NAME
    report_dir = tmp_path / REPORT_NAME
    photo_dir.mkdir()
    report_dir.mkdir()
    rows = []
    for name, color in [("a.jpg", "red"), ("b.jpg", "green"), ("c.jpg", "blue")]:
        path = photo_dir / name
        Image.new("RGB", (1200, 800), color).save(path)
        rows.append({"file": name, "source_group": "test", "bytes": path.stat().st_size,
                     "path": str(path)})
    with (report_dir / "待进一步筛选清单.csv").open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return tmp_path


@pytest.fixture
def server(volume):
    with QuickReviewServer(("127.0.0.1", 0), volume) as running:
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        yield running, volume
        running.shutdown()
        thread.join()


def request(running, path, payload=None, token=None, headers=None):
    headers = dict(headers or {})
    if token:
        headers["X-Review-Token"] = token
    body = json.dumps(payload).encode() if payload is not None else None
    req = Request(f"http://127.0.0.1:{running.server_port}{path}", data=body, headers=headers)
    return urlopen(req, timeout=5)


def test_keyboard_decisions_are_saved_and_resume(server):
    running, volume = server
    with request(running, "/api/bootstrap") as response:
        loaded = json.load(response)
    assert len(loaded["photos"]) == 3
    assert loaded["state"]["cursor"] == 0
    token = loaded["token"]
    with request(running, "/api/update", {"name": "a.jpg", "decision": "reject",
                                         "cursor": 1, "revision": 0}, token) as response:
        state = json.load(response)
    assert state["decisions"] == {"a.jpg": "reject"}
    assert state["cursor"] == 1
    saved = json.loads((volume / REPORT_NAME / "快速筛选进度.json").read_text())
    assert saved["decisions"] == {"a.jpg": "reject"}
    assert (volume / PHOTO_NAME / "a.jpg").exists()
    with request(running, "/api/update", {"name": "a.jpg", "decision": None,
                                         "cursor": 0, "revision": 1}, token) as response:
        undone = json.load(response)
    assert undone["decisions"] == {}


def test_export_and_preview_do_not_change_photos(server):
    running, volume = server
    with request(running, "/api/bootstrap") as response:
        token = json.load(response)["token"]
    with request(running, "/api/update", {"name": "b.jpg", "decision": "keep",
                                         "cursor": 2, "revision": 0}, token):
        pass
    query = urlencode({"name": "b.jpg", "size": 1800, "token": token})
    with request(running, "/api/photo?" + query) as response:
        assert response.headers["Cache-Control"] == "no-store"
        assert response.read().startswith(b"\xff\xd8")
    with request(running, "/api/export", {}, token) as response:
        exported = json.load(response)
    with (volume / REPORT_NAME / exported["filename"]).open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 3
    assert {row["文件名"]: row["决定"] for row in rows} == {
        "a.jpg": "未处理", "b.jpg": "保留", "c.jpg": "未处理"
    }
    assert len(list((volume / PHOTO_NAME).glob("*.jpg"))) == 3


def test_invalid_requests_do_not_change_state(server):
    running, volume = server
    for path, payload, token, expected in [
        ("/api/update", {"name": "a.jpg", "decision": "reject", "cursor": 1, "revision": 0}, None, 403),
        ("/api/update", {"name": "../private.jpg", "decision": "reject", "cursor": 1, "revision": 0}, running.token, 400),
        ("/api/update", {"name": "a.jpg", "decision": "reject", "cursor": 1, "revision": 9}, running.token, 409),
    ]:
        with pytest.raises(HTTPError) as failure:
            request(running, path, payload, token)
        assert failure.value.code == expected
    with pytest.raises(HTTPError) as failure:
        request(running, "/api/photo?" + urlencode({"name": "a.jpg", "token": "wrong"}))
    assert failure.value.code == 403
    state = json.loads((volume / REPORT_NAME / "快速筛选进度.json").read_text())
    assert state["decisions"] == {}


def test_resume_and_changed_manifest_guard(volume):
    with QuickReviewServer(("127.0.0.1", 0), volume) as first:
        first.update({"name": "a.jpg", "decision": "later", "cursor": 1, "revision": 0})
    with QuickReviewServer(("127.0.0.1", 0), volume) as resumed:
        assert resumed.state["decisions"] == {"a.jpg": "later"}
        assert resumed.state["cursor"] == 1
    Image.new("RGB", (1200, 800), "yellow").save(volume / PHOTO_NAME / "a.jpg")
    with pytest.raises(ValueError, match="照片清单已变化"):
        QuickReviewServer(("127.0.0.1", 0), volume)


def test_custom_review_dirs_resume_with_portable_manifest(volume):
    with QuickReviewServer(("127.0.0.1", 0), volume) as first:
        first.update({"name": "b.jpg", "decision": "keep", "cursor": 2, "revision": 0})
    photos = (volume / PHOTO_NAME).rename(volume / "候选照片")
    reports = (volume / REPORT_NAME).rename(volume / "选片记录")
    with (reports / MANIFEST_NAME).open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["file", "path"])
        for path in photos.iterdir():
            writer.writerow([path.name, path.name])
    with QuickReviewServer(("127.0.0.1", 0), volume, photo_dir=photos.name,
                           report_dir=reports.name) as resumed:
        assert resumed.state["decisions"] == {"b.jpg": "keep"}
        assert resumed.state["cursor"] == 2
        assert (reports / resumed.export()["filename"]).is_file()


def test_review_needs_explicit_volume(monkeypatch):
    monkeypatch.setattr("sys.argv", ["quick_photo_review"])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2


def test_rejects_escaped_paths_and_symlinks(volume):
    for name in ("..", "../other", str(volume / PHOTO_NAME), REPORT_NAME):
        with pytest.raises(ValueError):
            QuickReviewServer(("127.0.0.1", 0), volume, photo_dir=name)
    (volume / "link").symlink_to(volume / PHOTO_NAME, target_is_directory=True)
    with pytest.raises(ValueError, match="符号链接"):
        QuickReviewServer(("127.0.0.1", 0), volume, photo_dir="link")
    reports = volume / REPORT_NAME
    (reports / STATE_NAME).symlink_to(volume / "elsewhere")
    with pytest.raises(ValueError, match="符号链接"):
        QuickReviewServer(("127.0.0.1", 0), volume)
    assert not (volume / "elsewhere").exists()


def test_changed_symlinks_do_not_leak_photos_or_advance_progress(server):
    running, volume = server
    photo = volume / PHOTO_NAME / "a.jpg"
    moved_photo = photo.rename(volume / "outside.jpg")
    photo.symlink_to(moved_photo)
    with pytest.raises(HTTPError) as failure:
        request(running, "/api/photo?" + urlencode({"name": photo.name, "token": running.token}))
    assert failure.value.code == 400
    progress = volume / REPORT_NAME / STATE_NAME
    moved_progress = progress.rename(volume / "outside.json")
    progress.symlink_to(moved_progress)
    with pytest.raises(ValueError, match="符号链接"):
        running.update({"name": "a.jpg", "decision": "keep", "cursor": 1, "revision": 0})
    assert running.state["revision"] == 0
    assert running.state["decisions"] == {}
