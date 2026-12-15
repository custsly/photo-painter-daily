"""Shared input and output locations for the two photo review tools."""

from __future__ import annotations

from argparse import ArgumentParser
from pathlib import Path


PHOTO_NAME = "photos"
REPORT_NAME = "reports"


def add_review_paths(parser: ArgumentParser) -> None:
    parser.add_argument("--volume", type=Path, required=True, help="包含照片和报告的根目录")
    parser.add_argument("--photo-dir", default=PHOTO_NAME, help="根目录下的照片目录（默认 photos）")
    parser.add_argument("--report-dir", default=REPORT_NAME, help="根目录下的报告目录（默认 reports）")


def review_dirs(volume: Path, photo_dir: str, report_dir: str) -> tuple[Path, Path]:
    root = volume.expanduser().resolve(strict=True)

    def child(name: str) -> Path:
        relative = Path(name)
        if relative.anchor or not relative.parts or ".." in relative.parts:
            raise ValueError("照片和报告目录须为根目录下的相对路径")
        path = root / relative
        if path.resolve() != path or not path.is_dir():
            raise ValueError("照片和报告目录须已存在，且不能包含符号链接")
        return path

    photos, reports = child(photo_dir), child(report_dir)
    if photos.is_relative_to(reports) or reports.is_relative_to(photos):
        raise ValueError("请使用互相独立的照片和报告目录")
    return photos, reports


def review_file(directory: Path, name: str) -> Path:
    """Only use direct, non-symlink files in a previously validated directory."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or Path(name).anchor:
        raise ValueError("清单中只能使用文件名")
    path = directory / name
    if directory.resolve() != directory or path.is_symlink():
        raise ValueError("照片和报告文件不能通过符号链接访问")
    return path
