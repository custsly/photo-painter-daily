import csv
import json
import secrets
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest

from tools.photo_review_lan_server import (
    PAGE_ROUTE,
    PHOTO_ROUTE,
    REPORT_NAME,
    PHOTO_NAME,
    main,
    make_handler,
)

TEST_TOKEN = secrets.token_urlsafe(18)


def test_standalone_script_help(tmp_path):
    script = Path(__file__).resolve().parents[1] / "tools/photo_review_lan_server.py"
    result = subprocess.run([sys.executable, script, "--help"], cwd=tmp_path, capture_output=True,
                            text=True, check=True)
    for option in ("--volume", "--photo-dir", "--report-dir"):
        assert option in result.stdout


@pytest.fixture
def volume(tmp_path):
    report = tmp_path / REPORT_NAME
    photos = tmp_path / PHOTO_NAME
    report.mkdir()
    photos.mkdir()
    (report / "连拍照片_逐组挑选.html").write_text(
        "<html><script>image.src=photo.url;</script></html>", encoding="utf-8"
    )
    (report / "连拍相似分组.json").write_text(json.dumps({"groups": [{
        "group_id": "G001", "photos": [{"file": "a.jpg"}, {"file": "b.jpg"}]
    }]}), encoding="utf-8")
    (photos / "a.jpg").write_bytes(b"photo a")
    (photos / "b.jpg").write_bytes(b"photo b")
    return tmp_path


@pytest.fixture
def review_server(volume):
    with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(volume, TEST_TOKEN)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield server, volume
        server.shutdown()
        thread.join()


def request(server, route, picks=None, token=TEST_TOKEN):
    running, _ = server
    separator = "&" if "?" in route else "?"
    path = route + (separator + "token=" + token if token else "")
    body = json.dumps({"picks": picks}).encode() if picks is not None else None
    req = Request(f"http://127.0.0.1:{running.server_port}" + quote(path, safe="/?=&"), data=body)
    return urlopen(req, timeout=5)


def test_phone_export_writes_only_manifest_on_external_volume(review_server):
    _, root = review_server
    with request(review_server, "/api/export", {"G001": "a.jpg"}) as response:
        result = json.load(response)
    path = root / REPORT_NAME / result["filename"]
    assert path.exists()
    assert str(root) not in json.dumps(result)
    assert result["decided_groups"] == 1
    with path.open(encoding="utf-8-sig", newline="") as file:
        assert list(csv.reader(file)) == [
            ["组号", "文件名", "选择"],
            ["G001", "a.jpg", "保留"],
            ["G001", "b.jpg", "待移出"],
        ]
    assert (root / PHOTO_NAME / "a.jpg").read_bytes() == b"photo a"
    with request(review_server, "/api/export", {"G001": "__ALL__"}) as response:
        second = json.load(response)
    assert second["filename"] != result["filename"]


def test_export_rejects_invalid_choices_and_missing_token(review_server):
    _, root = review_server
    for picks in [{"G999": "a.jpg"}, {"G001": "missing.jpg"}, {}]:
        with pytest.raises(HTTPError) as failure:
            request(review_server, "/api/export", picks)
        assert failure.value.code == 400
    with pytest.raises(HTTPError) as failure:
        request(review_server, "/api/export", {"G001": "a.jpg"}, token="")
    assert failure.value.code == 403
    assert not list((root / REPORT_NAME).glob("连拍筛选选择_*.csv"))


def test_only_page_and_group_photos_are_readable(review_server, capsys):
    with request(review_server, "/") as response:
        assert quote(PAGE_ROUTE) in response.url
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert b"encodeURIComponent" in response.read()
    with request(review_server, PHOTO_ROUTE + "a.jpg") as response:
        assert response.headers["Cache-Control"] == "no-store"
        assert response.read() == b"photo a"
    for route in ["/api/export", PHOTO_ROUTE + "../private.jpg", "/private.jpg"]:
        with pytest.raises(HTTPError) as failure:
            request(review_server, route)
        assert failure.value.code == 404
    assert TEST_TOKEN not in capsys.readouterr().err


def test_custom_folders_and_disallowed_photo_links(volume):
    photos = (volume / PHOTO_NAME).rename(volume / "待选照片")
    reports = (volume / REPORT_NAME).rename(volume / "筛选记录")
    handler = make_handler(volume, TEST_TOKEN, photo_dir=photos.name, report_dir=reports.name)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with request((server, volume), PAGE_ROUTE) as response:
                page = response.read().decode()
                assert PHOTO_ROUTE in page
                assert photos.name not in page
            with request((server, volume), PHOTO_ROUTE + "a.jpg") as response:
                assert response.read() == b"photo a"
            other = (photos / "a.jpg").rename(volume / "other.jpg")
            (photos / "a.jpg").symlink_to(other)
            with pytest.raises(HTTPError) as failure:
                request((server, volume), PHOTO_ROUTE + "a.jpg")
            assert failure.value.code == 404
        finally:
            server.shutdown()
            thread.join()


def test_disallow_traversal_in_group_manifest(volume):
    group_file = volume / REPORT_NAME / "连拍相似分组.json"
    group_file.write_text(json.dumps({"groups": [
        {"group_id": "G001", "photos": [{"file": "../other.jpg"}]}
    ]}), encoding="utf-8")
    with pytest.raises(ValueError, match="文件名"):
        make_handler(volume, TEST_TOKEN)


@pytest.mark.parametrize("host", ["0.0.0.0", "8.8.8.8", "255.255.255.255"])
def test_reject_wildcard_and_non_lan_addresses(tmp_path, monkeypatch, host):
    monkeypatch.setattr("sys.argv", ["photo_review_lan_server", "--volume", str(tmp_path), "--host", host])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
