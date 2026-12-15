"""Serve a burst-review page and save its selections in the report directory.

The service never copies or changes the source photographs.
"""

from __future__ import annotations

import argparse
import csv
import json
import secrets
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from io import StringIO
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

if __package__:
    from .photo_review_paths import PHOTO_NAME, REPORT_NAME, add_review_paths, review_dirs, review_file
else:  # Support running the standalone script from outside the checkout.
    from photo_review_paths import PHOTO_NAME, REPORT_NAME, add_review_paths, review_dirs, review_file


PAGE_NAME = "连拍照片_逐组挑选.html"
PAGE_ROUTE = f"/{REPORT_NAME}/{PAGE_NAME}"
PHOTO_ROUTE = f"/{PHOTO_NAME}/"
EXPORT_ROUTE = "/api/export"
MAX_EXPORT_BYTES = 64 * 1024


def make_handler(volume: Path, token: str, *, photo_dir=PHOTO_NAME, report_dir=REPORT_NAME):
    if not token or not token.isascii():
        raise ValueError("口令须为非空 ASCII 字符串")
    photos, reports = review_dirs(volume, photo_dir, report_dir)
    page = review_file(reports, PAGE_NAME)
    group_file = review_file(reports, "连拍相似分组.json")
    groups = json.loads(group_file.read_text(encoding="utf-8"))["groups"]
    allowed_names = {photo["file"] for group in groups for photo in group["photos"]}
    group_by_id = {group["group_id"]: group for group in groups}
    if not allowed_names or not page.is_file():
        raise ValueError("挑选页面或候选照片清单不存在")
    for name in allowed_names:
        review_file(photos, name)

    # Existing pages may contain URLs relative to the original folder names.
    # Only keep the filename and send the token to our own photo route.
    html = page.read_text(encoding="utf-8")
    source = "image.src=photo.url;"
    replacement = (
        f"image.src='{PHOTO_ROUTE}'+new URL(photo.url,location.href).pathname.split('/').pop()+"
        "'?token='+encodeURIComponent(new URLSearchParams(location.search).get('token'));"
    )
    if html.count(source) != 1:
        raise ValueError("挑选页面缺少唯一的图片加载语句")
    page_data = html.replace(source, replacement).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            # The request URL contains the access token and possibly a filename.
            pass

        def end_headers(self):
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def _authorized(self, request):
            supplied = parse_qs(request.query).get("token", [""])[0]
            if not supplied.isascii() or not secrets.compare_digest(supplied, token):
                self.send_error(403)
                return False
            return True

        def do_HEAD(self):
            self._serve(body=False)

        def do_GET(self):
            self._serve(body=True)

        def do_POST(self):
            request = urlsplit(self.path)
            if not self._authorized(request):
                return
            if unquote(request.path) != EXPORT_ROUTE:
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if not 0 < length <= MAX_EXPORT_BYTES:
                self.send_error(400)
                return
            try:
                payload = json.loads(self.rfile.read(length))
                picks = payload["picks"]
                if not isinstance(picks, dict) or not picks:
                    raise ValueError("尚未选择照片")
                for group_id, choice in picks.items():
                    group = group_by_id.get(group_id)
                    if group is None or choice not in {
                        "__ALL__", *(photo["file"] for photo in group["photos"])
                    }:
                        raise ValueError("清单包含无效的分组或照片")
            except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
                self.send_error(400)
                return

            output = StringIO(newline="")
            writer = csv.writer(output, lineterminator="\r\n")
            writer.writerow(["组号", "文件名", "选择"])
            for group in groups:
                choice = picks.get(group["group_id"])
                if not choice:
                    continue
                for photo in group["photos"]:
                    result = "保留" if choice == "__ALL__" or choice == photo["file"] else "待移出"
                    writer.writerow([group["group_id"], photo["file"], result])

            stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
            for suffix in range(1000):
                ending = f"_{suffix}" if suffix else ""
                try:
                    target = review_file(reports, f"连拍筛选选择_{stamp}{ending}.csv")
                    with target.open("x", encoding="utf-8-sig", newline="") as result_file:
                        result_file.write(output.getvalue())
                    break
                except FileExistsError:
                    continue
                except (OSError, ValueError):
                    self.send_error(500)
                    return
            else:
                self.send_error(500)
                return

            data = json.dumps({"filename": target.name, "path": target.name,
                               "decided_groups": len(picks)}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _serve(self, body: bool):
            request = urlsplit(self.path)
            if not self._authorized(request):
                return

            route = unquote(request.path)
            if route == "/":
                self.send_response(302)
                self.send_header("Location", f"{quote(PAGE_ROUTE)}?token={quote(token, safe='')}")
                self.end_headers()
                return

            if route == PAGE_ROUTE:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page_data)))
                self.end_headers()
                if body:
                    self.wfile.write(page_data)
                return

            if not route.startswith(PHOTO_ROUTE):
                self.send_error(404)
                return
            filename = route[len(PHOTO_ROUTE) :]
            if filename not in allowed_names:
                self.send_error(404)
                return
            try:
                photo = review_file(photos, filename)
            except (OSError, ValueError):
                self.send_error(404)
                return
            if not photo.is_file():
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(photo.stat().st_size))
            self.end_headers()
            if body:
                try:
                    with photo.open("rb") as source_file:
                        while chunk := source_file.read(1024 * 1024):
                            self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_review_paths(parser)
    parser.add_argument("--host", type=IPv4Address, required=True, help="本机局域网 IPv4 地址")
    parser.add_argument("--port", type=int, default=18765)
    parser.add_argument("--token", help="重启时沿用已有链接中的口令；默认生成新口令")
    args = parser.parse_args()
    if args.host.is_unspecified or args.host.is_multicast or args.host.is_reserved or not args.host.is_private:
        parser.error("请指定本机的局域网 IPv4 地址，或 127.0.0.1 在本机试用")
    token = args.token or secrets.token_urlsafe(18)
    handler = make_handler(args.volume, token, photo_dir=args.photo_dir, report_dir=args.report_dir)
    server = ThreadingHTTPServer((str(args.host), args.port), handler)
    print(f"访问地址: http://{args.host}:{server.server_port}{quote(PAGE_ROUTE)}?token={quote(token, safe='')}", flush=True)
    print("按 Ctrl+C 停止。持有链接者可读取候选原图并将选择清单保存到报告目录。", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
