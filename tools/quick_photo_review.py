"""Keyboard-first, non-destructive photo review.

Run with: uv run python -m tools.quick_photo_review --volume /path/to/review
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import secrets
import tempfile
import threading
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageOps

from tools.calendar_generator.core import _capture_metadata, _select_primary_frame
from tools.photo_review_paths import PHOTO_NAME, REPORT_NAME, add_review_paths, review_dirs, review_file


MANIFEST_NAME = "待进一步筛选清单.csv"
STATE_NAME = "快速筛选进度.json"
DECISIONS = {"keep", "reject", "later"}
WEB_PAGE = Path(__file__).with_name("quick_photo_review.html")


def _atomic_json(path: Path, value: dict) -> None:
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=".快速筛选_", delete=False
    ) as target:
        temp = Path(target.name)
        json.dump(value, target, ensure_ascii=False, indent=2)
        target.write("\n")
        target.flush()
        os.fsync(target.fileno())
    os.replace(temp, path)


@lru_cache(maxsize=48)
def _preview(path: str, modified_ns: int, file_size: int, size: int) -> bytes:
    del modified_ns, file_size
    with Image.open(path) as original:
        _select_primary_frame(original)
        original.draft("RGB", (size, size))
        picture = ImageOps.exif_transpose(original).convert("RGB")
        picture.thumbnail((size, size))
        stream = BytesIO()
        picture.save(stream, format="JPEG", quality=88)
    return stream.getvalue()


class QuickReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, volume: Path, *, photo_dir=PHOTO_NAME, report_dir=REPORT_NAME):
        self.photo_dir, self.report_dir = review_dirs(volume, photo_dir, report_dir)
        self.state_path = review_file(self.report_dir, STATE_NAME)
        self.lock = threading.Lock()
        self.token = secrets.token_urlsafe(24)
        with review_file(self.report_dir, MANIFEST_NAME).open(encoding="utf-8-sig", newline="") as source:
            rows = list(csv.DictReader(source))
        if not rows or any(not row.get("file") or not row.get("path") for row in rows):
            raise ValueError("当前照片清单为空或格式不正确")
        physical = {
            path.name: path for path in self.photo_dir.iterdir()
            if not path.name.startswith("._") and not path.is_symlink() and path.is_file()
        }
        if len(rows) != len(physical) or {row["file"] for row in rows} != set(physical):
            raise ValueError("当前照片清单与照片目录不一致，请先核对筛选结果")
        self.paths = {}
        self.photos = []
        for row in rows:
            path = physical[row["file"]]
            if Path(row["path"]) not in (path, Path(path.name)):
                raise ValueError(f"照片路径与清单不一致: {row['file']}")
            stat = path.stat()
            with Image.open(path) as image:
                _select_primary_frame(image)
                width, height, image_format = *image.size, image.format
            captured, _, exif_error = _capture_metadata(str(path), stat.st_mtime_ns, stat.st_size)
            self.paths[path.name] = path
            self.photos.append({"name": path.name, "captured_at": captured,
                                "width": width, "height": height, "format": image_format,
                                "bytes": stat.st_size, "exif_error": exif_error})
        self.photos.sort(key=lambda photo: (photo["captured_at"] is None,
                                            photo["captured_at"] or "", photo["name"].casefold()))
        fingerprint = "\n".join(
            f"{photo['name']}\t{photo['bytes']}\t{self.paths[photo['name']].stat().st_mtime_ns}"
            for photo in self.photos
        )
        self.dataset_hash = hashlib.sha256(fingerprint.encode()).hexdigest()
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
            if self.state.get("dataset_hash") != self.dataset_hash:
                raise ValueError("照片清单已变化；为保护已有筛选进度，不能自动覆盖旧进度")
            if not isinstance(self.state.get("decisions"), dict) or any(
                name not in self.paths or decision not in DECISIONS
                for name, decision in self.state["decisions"].items()
            ):
                raise ValueError("已保存的筛选进度格式不正确")
            if type(self.state.get("revision")) is not int or self.state["revision"] < 0:
                raise ValueError("已保存的进度版本无效")
            if not isinstance(self.state.get("cursor"), int) or not 0 <= self.state["cursor"] < len(self.photos):
                raise ValueError("已保存的浏览位置无效")
        else:
            self.state = {"version": 1, "dataset_hash": self.dataset_hash,
                          "revision": 0, "cursor": 0, "decisions": {},
                          "updated_at": datetime.now().astimezone().isoformat()}
            _atomic_json(self.state_path, self.state)
        super().__init__(address, QuickReviewHandler)

    def update(self, payload: dict) -> dict:
        with self.lock:
            if type(payload.get("revision")) is not int or payload["revision"] != self.state["revision"]:
                raise RuntimeError("筛选进度已在另一个页面更新，请刷新")
            cursor = payload.get("cursor")
            if type(cursor) is not int or not 0 <= cursor < len(self.photos):
                raise ValueError("浏览位置无效")
            decisions = self.state["decisions"].copy()
            if "name" in payload:
                name, decision = payload["name"], payload.get("decision")
                if name not in self.paths or decision not in DECISIONS | {None}:
                    raise ValueError("照片或筛选决定无效")
                if decision is None:
                    decisions.pop(name, None)
                else:
                    decisions[name] = decision
            updated = {**self.state, "cursor": cursor, "decisions": decisions,
                       "revision": self.state["revision"] + 1,
                       "updated_at": datetime.now().astimezone().isoformat()}
            _atomic_json(review_file(self.report_dir, STATE_NAME), updated)
            self.state = updated
            return dict(updated)

    def export(self) -> dict:
        with self.lock:
            stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
            for suffix in range(1000):
                ending = f"_{suffix}" if suffix else ""
                target = review_file(self.report_dir, f"快速筛选决定_{stamp}{ending}.csv")
                try:
                    with target.open("x", encoding="utf-8-sig", newline="") as output:
                        writer = csv.writer(output)
                        writer.writerow(["文件名", "决定", "拍摄时间", "宽度", "高度", "原图路径"])
                        for photo in self.photos:
                            decision = self.state["decisions"].get(photo["name"])
                            writer.writerow([photo["name"],
                                             {"keep": "保留", "reject": "排除", "later": "待定"}.get(decision, "未处理"),
                                             photo["captured_at"] or "", photo["width"], photo["height"],
                                             str(self.paths[photo["name"]])])
                    return {"filename": target.name, "path": str(target),
                            "decisions": len(self.state["decisions"])}
                except FileExistsError:
                    continue
            raise OSError("无法创建唯一的导出文件名")


class QuickReviewHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _respond(self, data, status=200, content_type="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _local_request(self):
        expected = f"127.0.0.1:{self.server.server_port}"
        return self.headers.get("Host") == expected and self.headers.get("Origin", "http://" + expected) == "http://" + expected

    def do_GET(self):
        if not self._local_request():
            return self._respond({"error": "只允许从本机访问"}, 403)
        url = urlsplit(self.path)
        if url.path == "/":
            return self._respond(WEB_PAGE.read_bytes(), content_type="text/html; charset=utf-8")
        if url.path == "/api/bootstrap":
            return self._respond({"photos": self.server.photos, "state": self.server.state,
                                  "token": self.server.token, "state_path": str(self.server.state_path)})
        if url.path == "/api/photo":
            query = parse_qs(url.query)
            name = query.get("name", [""])[0]
            token = query.get("token", [""])[0]
            if not token.isascii() or not secrets.compare_digest(token, self.server.token):
                return self._respond({"error": "会话已过期，请刷新页面"}, 403)
            if name not in self.server.paths:
                return self._respond({"error": "照片不在当前清单中"}, 404)
            try:
                size = int(query.get("size", ["1800"])[0])
                if size not in (1800, 3200):
                    raise ValueError()
                path = review_file(self.server.photo_dir, name)
                stat = path.stat()
                data = _preview(str(path), stat.st_mtime_ns, stat.st_size, size)
                return self._respond(data, content_type="image/jpeg")
            except (OSError, ValueError) as error:
                return self._respond({"error": f"无法生成预览: {error}"}, 400)
        return self._respond({"error": "页面不存在"}, 404)

    def do_POST(self):
        if not self._local_request():
            return self._respond({"error": "只允许从本机访问"}, 403)
        token = self.headers.get("X-Review-Token", "")
        if not token.isascii() or not secrets.compare_digest(token, self.server.token):
            return self._respond({"error": "会话已过期，请刷新页面"}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16_384:
                raise ValueError("请求内容大小不合法")
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("请求格式不正确")
            if self.path == "/api/update":
                return self._respond(self.server.update(payload))
            if self.path == "/api/export":
                return self._respond(self.server.export())
            return self._respond({"error": "接口不存在"}, 404)
        except RuntimeError as error:
            return self._respond({"error": str(error)}, 409)
        except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as error:
            return self._respond({"error": str(error)}, 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_review_paths(parser)
    parser.add_argument("--port", type=int, default=18766)
    args = parser.parse_args()
    with QuickReviewServer(("127.0.0.1", args.port), args.volume,
                           photo_dir=args.photo_dir, report_dir=args.report_dir) as server:
        print(f"键盘速筛已就绪：http://127.0.0.1:{server.server_port}/", flush=True)
        print(f"照片 {len(server.photos)} 张；进度仅写入 {server.state_path}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
