"""Loopback-only UI for the same calendar core used by the CLI."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import mimetypes
from pathlib import Path
import secrets
import subprocess
import sys
import threading
from urllib.parse import parse_qs, urlparse
import webbrowser

from PIL import Image, ImageOps

from .batch import generate, write_json
from .core import _select_primary_frame, initialize_exif, render_entry, resolve_config, scan_photos

WEB = Path(__file__).parent / 'web'


def choose_directory(initial=''):
    """Open the operating system's directory picker and return its selection."""
    start = Path(initial).expanduser().resolve() if initial and Path(initial).expanduser().is_dir() else None
    if sys.platform == 'darwin':
        script = 'POSIX path of (choose folder with prompt "选择照片文件夹"'
        if start:
            escaped = str(start).replace('\\', '\\\\').replace('"', '\\"')
            script += f' default location POSIX file "{escaped}"'
        result = subprocess.run(['osascript', '-e', script + ')'], capture_output=True, text=True, check=False)
        if result.returncode:
            if 'User canceled' in result.stderr or '-128' in result.stderr:
                return None
            raise OSError(result.stderr.strip() or '无法打开目录选择器')
        return str(Path(result.stdout.strip()).resolve())

    try:
        import tkinter
        from tkinter import filedialog
    except ImportError as exc:
        raise OSError('当前系统无法打开目录选择器，请使用 --photo-dir 指定目录') from exc
    try:
        window = tkinter.Tk()
        window.withdraw()
        selected = filedialog.askdirectory(title='选择照片文件夹', initialdir=str(start) if start else None)
        window.destroy()
        return str(Path(selected).resolve()) if selected else None
    except tkinter.TclError as exc:
        raise OSError('当前系统无法打开目录选择器，请使用 --photo-dir 指定目录') from exc


@lru_cache(maxsize=512)
def _thumbnail_bytes(path, modified_ns, file_size, size):
    """Cache rendered bytes while the source file identity stays unchanged."""
    del modified_ns, file_size
    with Image.open(path) as original:
        _select_primary_frame(original)
        original.draft('RGB', (size, size))
        picture = ImageOps.exif_transpose(original).convert('RGB')
        picture.thumbnail((size, size))
        stream = BytesIO()
        picture.save(stream, format='JPEG', quality=86)
    return stream.getvalue()


class CalendarServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, defaults):
        super().__init__(address, Handler)
        self.token = secrets.token_urlsafe(32)
        self.defaults = defaults
        self.allowed_photos = set()
        self.jobs = {}
        self.lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=1)

    def server_close(self):
        super().server_close()
        self.executor.shutdown(wait=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Do not print personal photo paths from query strings.
        pass

    def respond(self, data, status=200, content_type='application/json; charset=utf-8'):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        try:
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' blob:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            # The browser may leave while a large photo scan is still finishing.
            return

    def check_local(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host') != expected:
            raise ValueError('请通过本机 127.0.0.1 地址访问')
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + expected:
            raise ValueError('不接受其他网站的请求')

    def do_GET(self):
        try:
            self.check_local()
            url = urlparse(self.path)
            query = parse_qs(url.query)
            if url.path == '/api/defaults':
                return self.respond({**self.server.defaults, 'token': self.server.token})
            if url.path == '/api/photos':
                photos = scan_photos(query.get('directory', [''])[0])
                self.server.allowed_photos.update(p['path'] for p in photos)
                return self.respond({'photos': photos, 'warnings': []})
            if url.path == '/api/thumbnail':
                path = str(Path(query.get('path', [''])[0]).expanduser().resolve())
                if path not in self.server.allowed_photos:
                    raise ValueError('请先选择照片目录或加载配置')
                size = int(query.get('size', ['320'])[0])
                if size not in (320, 720, 1280):
                    raise ValueError('缩略图尺寸不受支持')
                stat = Path(path).stat()
                data = _thumbnail_bytes(path, stat.st_mtime_ns, stat.st_size, size)
                return self.respond(data, content_type='image/jpeg')
            if url.path.startswith('/api/jobs/'):
                with self.server.lock:
                    job = self.server.jobs.get(url.path.rsplit('/', 1)[-1])
                    if job is None:
                        return self.respond({'error': '任务不存在'}, 404)
                    return self.respond(dict(job))
            assets = {'/': 'index.html', '/index.html': 'index.html', '/style.css': 'style.css',
                      '/app.js': 'app.js', '/icon.svg': 'icon.svg', '/favicon.ico': 'icon.svg'}
            if url.path in assets:
                file = WEB / assets[url.path]
                return self.respond(file.read_bytes(), content_type=mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
            self.respond({'error': '页面不存在'}, 404)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            self.respond({'error': str(exc)}, 400)

    def do_POST(self):
        try:
            self.check_local()
            if not secrets.compare_digest(self.headers.get('X-PhotoPainter-Token', ''), self.server.token):
                return self.respond({'error': '会话已失效，请刷新页面'}, 403)
            length = int(self.headers.get('Content-Length', '0'))
            if length < 1 or length > 4_000_000:
                raise ValueError('请求为空或配置超过大小限制')
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError('请求必须为 JSON 对象')
            if self.path == '/api/select-directory':
                directory = choose_directory(payload.get('initial', ''))
                return self.respond({'directory': directory})
            if self.path == '/api/initialize-exif':
                result = initialize_exif(payload['config'])
                self.server.allowed_photos.update(row['source'] for row in result['entries'])
                self.server.allowed_photos.update(result['config'].get('unassigned_photos', []))
                return self.respond(result)
            if self.path == '/api/load-config':
                config = json.loads(Path(payload['path']).expanduser().read_text(encoding='utf-8'))
                resolved = resolve_config(config, allow_empty=True)
                self.server.allowed_photos.update(row['source'] for row in resolved['entries'])
                self.server.allowed_photos.update(resolved['config'].get('unassigned_photos', []))
                self.server.allowed_photos.update(resolved['config'].get('excluded_photos', []))
                return self.respond({'config': config})
            if self.path == '/api/save-config':
                resolve_config(payload['config'], allow_empty=True)
                path = Path(payload['path']).expanduser().resolve()
                write_json(path, payload['config'])
                return self.respond({'path': str(path)})
            if self.path == '/api/resolve':
                resolved = resolve_config(payload['config'], allow_empty=True)
                self.server.allowed_photos.update(row['source'] for row in resolved['entries'])
                return self.respond(resolved)
            if self.path == '/api/preview':
                resolved = resolve_config(payload['config'], allow_empty=True)
                entry = next((row for row in resolved['entries'] if row['date'] == payload['date'] and row['index'] == payload['index']), None)
                if entry is None:
                    raise ValueError('该日期或照片编号不存在')
                stream = BytesIO()
                render_entry(entry, resolved['config']['orientation'], resolved['config']['font']).save(stream, format='BMP')
                return self.respond(stream.getvalue(), content_type='image/bmp')
            if self.path == '/api/generate':
                # Freeze inputs before work starts; the UI may continue editing its own copy.
                config = resolve_config(payload['config'])['config']
                destination = str(Path(payload['output_dir']).expanduser().resolve())
                if Path(destination).exists():
                    raise ValueError('输出目录已存在，请选择一个新目录')
                with self.server.lock:
                    if any(j['status'] == 'running' for j in self.server.jobs.values()):
                        raise ValueError('已有批次正在生成，请等其完成')
                    job_id = secrets.token_hex(8)
                    self.server.jobs[job_id] = {'status': 'running', 'progress': 0, 'total': 0}

                def execute():
                    def progress(done, total):
                        with self.server.lock:
                            self.server.jobs[job_id].update(progress=done, total=total)
                    try:
                        result = generate(config, destination, progress)
                        with self.server.lock:
                            self.server.jobs[job_id].update(status='complete', result=result)
                    except Exception as exc:
                        with self.server.lock:
                            self.server.jobs[job_id].update(status='failed', error=str(exc))
                self.server.executor.submit(execute)
                return self.respond({'job_id': job_id}, 202)
            self.respond({'error': '接口不存在'}, 404)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            self.respond({'error': str(exc)}, 400)


def serve(port=8765, photo_dir='', start_date='', end_date='', mapping_mode='strict', open_browser=False, test_mode=False):
    defaults = {'photo_dir': photo_dir, 'start_date': start_date, 'end_date': end_date,
                'mapping_mode': mapping_mode,
                'test_mode': test_mode,
                'output_dir': str(Path.cwd() / 'outputs' / ('calendar-' + datetime.now().strftime('%Y%m%d-%H%M%S')))}
    with CalendarServer(('127.0.0.1', port), defaults) as server:
        url = f'http://127.0.0.1:{server.server_port}'
        print(f'PhotoPainter 日历：{url}', flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print('正在关闭；已开始的批次会完成写入。', flush=True)
