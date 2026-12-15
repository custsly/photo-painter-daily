"""Reproducible batches and verified, non-destructive SD exports."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tempfile
from datetime import date, timedelta

from PIL import Image, ImageDraw, __version__ as pillow_version

from .core import DEFAULT_FONT, preflight, render_entry, resolve_config, validate_bmp


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def write_previews(root, records):
    """Make a small index from final decoded BMPs; never mix previews into pic."""
    root = Path(root)
    preview = root / 'preview'
    preview.mkdir()
    selected = sorted({round(i * (len(records)-1) / min(11, max(1, len(records)-1)))
                       for i in range(min(12, len(records)))})
    columns = min(4, len(selected))
    sheet = Image.new('RGB', (columns * 200, ((len(selected)+columns-1)//columns)*350), '#f4f1eb')
    draw = ImageDraw.Draw(sheet)
    for position, index in enumerate(selected):
        row = records[index]
        with Image.open(root / 'pic' / row['filename']) as source:
            thumb = source.convert('RGB')
            if position == 0:
                thumb.save(preview / 'first.png')
            thumb.thumbnail((180, 300), Image.Resampling.LANCZOS)
            x, y = (position % columns)*200, (position // columns)*350
            sheet.paste(thumb, (x+(200-thumb.width)//2, y+10))
            draw.text((x+10, y+320), row['filename'], fill='black')
    sheet.save(preview / 'contact-sheet.jpg', quality=92)


def discard_generated_appledouble(directory, filenames):
    """Remove macOS sidecars for files this batch created on non-APFS drives."""
    directory = Path(directory)
    for filename in filenames:
        sidecar = directory / ('._' + filename)
        if sidecar.is_file() and not sidecar.is_symlink():
            sidecar.unlink()


def generate(config, output_dir, progress=None):
    output = Path(output_dir).expanduser().resolve()
    if output.exists():
        raise ValueError(f'输出目录已存在，请选择新目录：{output}')
    resolved = resolve_config(config)
    if progress:
        progress(0, len(resolved['entries']))
    warnings = list(resolved.get('warnings', [])) + preflight(resolved)
    cfg, entries = resolved['config'], resolved['entries']
    output.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output.parent).free < len(entries) * 1152054 + 10_000_000:
        raise ValueError('可用空间不足，无法生成完整批次')
    lock = output.parent / ('.' + output.name + '.lock')
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise ValueError(f'该输出目录正在生成，或存在中断锁：{lock}') from exc
    stage = None
    try:
        if output.exists():
            raise ValueError(f'输出目录已存在：{output}')
        stage = Path(tempfile.mkdtemp(prefix='.' + output.name + '-', dir=output.parent))
        pic = stage / 'pic'
        pic.mkdir()
        sources = {item['source']: digest(item['source']) for item in entries}
        font = Path(cfg.get('font') or DEFAULT_FONT).expanduser().resolve()
        font_hash = digest(font)
        records = []
        for ordinal, entry in enumerate(entries, 1):
            destination = pic / entry['filename']
            render_entry(entry, cfg.get('orientation', 'portrait'), str(font)).save(destination, format='BMP')
            info = validate_bmp(destination)
            records.append({**entry, 'source_sha256': sources[entry['source']], 'bmp': info})
            if progress:
                progress(ordinal, len(entries))
        discard_generated_appledouble(pic, (row['filename'] for row in records))
        # Detect edits during a batch rather than silently mixing source versions.
        if any(digest(path) != checksum for path, checksum in sources.items()):
            raise ValueError('生成期间照片内容发生变化，请重新生成')
        if digest(font) != font_hash:
            raise ValueError('生成期间字体内容发生变化，请重新生成')
        write_json(stage / 'config.resolved.json', cfg)
        manifest = {
            'schema_version': 1, 'status': 'complete',
            'start_date': cfg['start_date'], 'end_date': cfg['end_date'],
            'orientation': cfg.get('orientation', 'portrait'),
            'export_policy': cfg.get('export_policy', 'require_all'),
            'skipped_dates': resolved.get('empty_dates', []),
            'timezone': 'Asia/Shanghai', 'naming': 'YYYYMMDD-index.bmp',
            'font': {'path': str(font), 'sha256': font_hash},
            'environment': {'python': platform.python_version(), 'pillow': pillow_version},
            'config_sha256': digest(stage / 'config.resolved.json'),
            'warnings': sorted(set(warnings)), 'entries': records,
        }
        write_json(stage / 'manifest.json', manifest)
        verify(stage)
        write_previews(stage, records)
        # New complete directory appears only after every file has passed verification.
        if output.exists():
            raise ValueError(f'输出目录已存在：{output}')
        stage.rename(output)
        stage = None
        return {'output_dir': str(output), 'files': len(records),
                'days': len({row['date'] for row in records}),
                'skipped_dates': manifest['skipped_dates'],
                'manifest': str(output / 'manifest.json'), 'warnings': manifest['warnings']}
    finally:
        if stage is not None:
            shutil.rmtree(stage)
        lock.rmdir()


def verify(output_dir):
    root = Path(output_dir).expanduser().resolve()
    try:
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
        if manifest['schema_version'] != 1 or manifest['status'] != 'complete':
            raise ValueError('批次尚未完成或清单版本不支持')
        if digest(root / 'config.resolved.json') != manifest['config_sha256']:
            raise ValueError('批次配置校验失败')
        config = json.loads((root / 'config.resolved.json').read_text(encoding='utf-8'))
        if any(config[key] != manifest[key] for key in ('start_date', 'end_date', 'orientation')):
            raise ValueError('清单日期范围或方向与配置不一致')
        if manifest['orientation'] not in ('portrait', 'landscape'):
            raise ValueError('清单画面方向无效')
        start, end = date.fromisoformat(manifest['start_date']), date.fromisoformat(manifest['end_date'])
        if end < start:
            raise ValueError('日期范围倒置')
        all_dates = {(start + timedelta(days=n)).isoformat() for n in range((end-start).days+1)}
        if set(config['dates']) != all_dates:
            raise ValueError('批次配置中的日期范围不完整')
        policy = config.get('export_policy', 'require_all')
        if policy not in ('require_all', 'assigned_only') or manifest.get('export_policy', 'require_all') != policy:
            raise ValueError('清单与配置的导出规则不一致')
        skipped = sorted(day for day in all_dates if not config['dates'][day])
        if manifest.get('skipped_dates', []) != skipped:
            raise ValueError('清单的空日期记录与配置不一致')
        if skipped and policy == 'require_all':
            raise ValueError('完整日期批次不允许缺少照片')
        expected_dates = all_dates - set(skipped)
        records = manifest['entries']
        if not records or {row['date'] for row in records} != expected_dates:
            raise ValueError('日期覆盖不完整或有范围外日期')
        names = set()
        indexes = {}
        size = (480, 800) if manifest['orientation'] == 'portrait' else (800, 480)
        for row in records:
            day, index, filename = date.fromisoformat(row['date']), row['index'], row['filename']
            if type(index) is not int or index < 1 or filename != f'{day:%Y%m%d}-{index}.bmp':
                raise ValueError(f'日期、编号与文件名不一致：{filename}')
            if filename in names or not re.fullmatch(r'\d{8}-[1-9]\d*\.bmp', filename):
                raise ValueError(f'重复或非法文件名：{filename}')
            names.add(filename)
            indexes.setdefault(row['date'], []).append(index)
            planned = config['dates'][row['date']]
            if index > len(planned):
                raise ValueError(f'清单图片数量与配置不一致：{filename}')
            photo = planned[index - 1]
            if row['source'] in config.get('excluded_photos', []):
                raise ValueError(f'清单包含已弃用照片：{filename}')
            if (row['source'] != photo['path'] or any(row[k] != photo[k] for k in ('fit', 'focus', 'zoom'))
                    or row.get('event') != config['events'].get(row['date'])):
                raise ValueError(f'清单图片映射与配置不一致：{filename}')
            file = root / 'pic' / filename
            if file.is_symlink():
                raise ValueError(f'输出图片不允许符号链接：{filename}')
            info = validate_bmp(file)
            if (info['width'], info['height']) != size or info['sha256'] != row['bmp']['sha256']:
                raise ValueError(f'图片尺寸或哈希校验失败：{filename}')
        for day, values in indexes.items():
            if sorted(values) != list(range(1, len(config['dates'][day])+1)):
                raise ValueError(f'{day} 的图片编号不连续')
        if {p.name for p in (root / 'pic').iterdir()} != names:
            raise ValueError('pic 目录存在缺失或清单以外的文件')
        return {'files': len(records), 'days': len(indexes), 'skipped_dates': skipped, 'output_dir': str(root)}
    except (KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
        raise ValueError(f'批次校验失败：{exc}') from exc


def copy_to_sd(output_dir, card_root):
    checked = verify(output_dir)
    root = Path(output_dir).expanduser().resolve()
    card = Path(card_root).expanduser().resolve()
    if not card.is_dir():
        raise ValueError('SD 卡根目录不存在；请先挂载 FAT32 卡')
    if card == root or root in card.parents or card in root.parents:
        raise ValueError('SD 目标目录不能与生成批次重叠')
    target = card / 'pic'
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError('SD 卡 pic 必须是普通目录')
    files = sorted((root / 'pic').iterdir())
    batch_names = {source.name for source in files}
    batch_dates = {source.name[:8] for source in files} | {day.replace('-', '') for day in checked['skipped_dates']}
    if target.exists():
        for existing in target.iterdir():
            if existing.is_symlink() or not existing.is_file() or not re.fullmatch(r'\d{8}-[1-9]\d*\.bmp', existing.name):
                raise ValueError(f'SD 卡 pic 含未识别项目，请先自行整理：{existing.name}')
            if existing.name[:8] in batch_dates and existing.name not in batch_names:
                raise ValueError(f'SD 卡存在当天多余的旧图片，请先自行整理：{existing.name}')
        for source in files:
            dest = target / source.name
            if dest.exists() and digest(dest) != digest(source):
                raise ValueError(f'SD 卡存在内容不同的同名文件，不覆盖：{source.name}')
    needed = sum(p.stat().st_size for p in files if not (target / p.name).exists())
    if shutil.disk_usage(card).free < needed:
        raise ValueError('SD 卡剩余空间不足')
    target.mkdir(exist_ok=True)
    copied = 0
    for source in files:
        dest = target / source.name
        if not dest.exists():
            # Exclusive creation never overwrites a concurrent or existing file.
            created = False
            try:
                with dest.open('xb') as stream:
                    created = True
                    with source.open('rb') as incoming:
                        shutil.copyfileobj(incoming, stream)
                        stream.flush()
                        os.fsync(stream.fileno())
            except FileExistsError as exc:
                raise ValueError(f'复制期间目标文件已出现：{dest.name}') from exc
            except BaseException:
                if created:
                    dest.unlink(missing_ok=True)
                raise
            copied += 1
        validate_bmp(dest)
        if digest(dest) != digest(source):
            raise ValueError(f'SD 卡复制校验失败：{source.name}')
    return {**checked, 'card_root': str(card), 'copied': copied, 'verified': len(files)}
