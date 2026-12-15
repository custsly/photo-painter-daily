import json
from io import BytesIO
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from tools.calendar_generator import server as server_module
from tools.calendar_generator.server import CalendarServer


@pytest.fixture
def server(tmp_path):
    with CalendarServer(('127.0.0.1', 0), {'photo_dir': str(tmp_path)}) as running:
        thread = threading.Thread(target=running.serve_forever, daemon=True)
        thread.start()
        yield running, tmp_path
        running.shutdown()
        thread.join()


def request(server, path, data=None, token=None, headers=None):
    running, _ = server
    headers = dict(headers or {})
    if token:
        headers['X-PhotoPainter-Token'] = token
    payload = json.dumps(data).encode() if data is not None else None
    req = Request(f'http://127.0.0.1:{running.server_port}' + path, data=payload, headers=headers)
    return urlopen(req, timeout=10)


def test_static_and_session(server):
    with request(server, '/') as response:
        assert response.status == 200
        assert b'app.js' in response.read()
        assert "frame-ancestors 'none'" in response.headers['Content-Security-Policy']
    with request(server, '/icon.svg') as response:
        assert response.headers['Content-Type'] == 'image/svg+xml'
        assert b'<svg' in response.read()
    with request(server, '/favicon.ico') as response:
        assert response.headers['Content-Type'] == 'image/svg+xml'
        assert b'<svg' in response.read()
    with request(server, '/api/defaults') as response:
        assert json.load(response)['token'] == server[0].token
    with request(server, '/style.css') as response:
        style = response.read()
        assert b'selection-workspace' in style
        assert b'scan-loading' in style
        assert b'warning-files' in style


def test_request_isolation(server):
    for path, data, token, headers, code in [
        ('/api/resolve', {}, None, {}, 403),
        ('/api/resolve', {}, server[0].token, {'Origin': 'https://other.example'}, 400),
        ('/api/defaults', None, None, {'Host': 'other.example'}, 400),
        ('/api/thumbnail?path=/etc/passwd', None, None, {}, 400),
        ('/../pyproject.toml', None, None, {}, 404),
    ]:
        with pytest.raises(HTTPError) as failure:
            request(server, path, data, token, headers)
        assert failure.value.code == code


def test_empty_photo_directory_is_rejected_and_picker_returns_selection(server, monkeypatch):
    running, root = server
    with pytest.raises(HTTPError) as failure:
        request(server, '/api/photos?directory=')
    assert failure.value.code == 400
    monkeypatch.setattr(server_module, 'choose_directory', lambda initial='': str(root))
    with request(server, '/api/select-directory', {'initial': ''}, running.token) as response:
        assert json.load(response) == {'directory': str(root)}


def test_preview_and_exclusive_save(server):
    running, root = server
    photo = root / 'photo.png'
    Image.new('RGB', (500, 800), 'red').save(photo)
    config = {'start_date': '2028-02-29', 'end_date': '2028-02-29',
              'dates': {'2028-02-29': [{'path': str(photo)}]}}
    with request(server, '/api/resolve', {'config': config}, running.token) as response:
        resolved = json.load(response)
        assert resolved['entries'][0]['filename'] == '20280229-1.bmp'
    with request(server, '/api/preview', {'config': config, 'date': '2028-02-29', 'index': 1}, running.token) as response:
        assert response.headers['Content-Type'] == 'image/bmp'
        assert len(response.read()) == 1152054
    saved = root / 'saved.json'
    with request(server, '/api/save-config', {'config': config, 'path': str(saved)}, running.token) as response:
        assert response.status == 200
    with pytest.raises(HTTPError):
        request(server, '/api/save-config', {'config': config, 'path': str(saved)}, running.token)
    with request(server, '/api/load-config', {'path': str(saved)}, running.token) as response:
        assert json.load(response)['config'] == config


def test_large_review_thumbnail_and_invalid_size(server):
    running, root = server
    photo = root / 'wide.png'
    Image.new('RGB', (1600, 900), 'blue').save(photo)
    with request(server, '/api/photos?directory=' + str(root)) as response:
        scanned = json.load(response)['photos']
    assert scanned[0]['width'] == 1600
    with request(server, '/api/thumbnail?size=1280&path=' + str(photo)) as response:
        assert response.headers['Content-Type'] == 'image/jpeg'
        assert len(response.read()) > 1000
    with pytest.raises(HTTPError) as failure:
        request(server, '/api/thumbnail?size=999&path=' + str(photo))
    assert failure.value.code == 400


def test_mpo_thumbnail_uses_primary_frame(tmp_path):
    path = tmp_path / 'camera.jpg'
    Image.new('RGB', (120, 80), 'red').save(
        path, format='MPO', save_all=True,
        append_images=[Image.new('RGB', (40, 30), 'blue')],
        quality=100, subsampling=0,
    )
    stat = path.stat()
    data = server_module._thumbnail_bytes(str(path), stat.st_mtime_ns, stat.st_size, 64)
    with Image.open(BytesIO(data)) as thumbnail:
        assert thumbnail.size == (64, 43)
        assert thumbnail.getpixel((32, 21))[0] > 240


def test_exif_initialization_and_incomplete_draft_roundtrip(server):
    running, root = server
    dated = root / 'dated.jpg'
    exif = Image.Exif()
    exif[36867] = '2024:09:21 10:30:00'
    Image.new('RGB', (100, 160), 'blue').save(dated, exif=exif)
    Image.new('RGB', (100, 160), 'white').save(root / 'undated.png')
    config = {'start_date': '2026-09-21', 'end_date': '2026-09-23', 'photo_dir': str(root)}
    with request(server, '/api/initialize-exif', {'config': config}, running.token) as response:
        initialized = json.load(response)
    assert initialized['report']['matched_photos'] == 1
    assert initialized['empty_dates'] == ['2026-09-22', '2026-09-23']
    config = initialized['config']
    assert config['mapping_mode'] == 'manual'
    saved = root / 'draft.json'
    with request(server, '/api/save-config', {'config': config, 'path': str(saved)}, running.token) as response:
        assert response.status == 200
    with request(server, '/api/load-config', {'path': str(saved)}, running.token) as response:
        assert json.load(response)['config'] == config
    with request(server, '/api/preview', {'config': config, 'date': '2026-09-21', 'index': 1}, running.token) as response:
        assert response.read()[:2] == b'BM'
    with pytest.raises(HTTPError) as failure:
        request(server, '/api/generate', {'config': config, 'output_dir': str(root/'not-complete')}, running.token)
    assert failure.value.code == 400
