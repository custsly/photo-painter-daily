"""Deterministic calendar composition and strict PhotoPainter BMP validation."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import hashlib
import math
import struct

from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps
from fontTools.ttLib import TTFont

PALETTE = ((0, 0, 0), (255, 255, 255), (255, 0, 0), (255, 255, 0), (0, 0, 255), (0, 255, 0))
DEFAULT_FONT = Path(__file__).resolve().parents[2] / 'assets/fonts/NotoSansCJKsc-Medium.otf'
COLORS = {'black': PALETTE[0], 'red': PALETTE[2], 'blue': PALETTE[4], 'green': PALETTE[5]}
EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp'}
WEEKDAYS = ('星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日')


def _select_primary_frame(image):
    """Select the full-resolution primary image from an MPO container."""
    frame_count = getattr(image, 'n_frames', 1)
    if frame_count != 1 and image.format != 'MPO':
        raise ValueError('不支持多帧或动画图片')
    if image.format == 'MPO':
        # Camera MPO files put the original photograph in frame 0 and append
        # lower-resolution thumbnails/previews as later MP entries.
        image.seek(0)
    return image


def _object(value, allowed, context):
    if not isinstance(value, dict):
        raise ValueError(f'{context} 必须是对象')
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f'{context} 包含未知字段: {", ".join(sorted(unknown))}')


def _date(value):
    if not isinstance(value, str):
        raise ValueError('日期必须采用 YYYY-MM-DD 格式')
    try:
        result = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f'无效日期: {value}') from exc
    if result.isoformat() != value:
        raise ValueError(f'日期必须采用 YYYY-MM-DD 格式: {value}')
    return result


def _integer(value, name, minimum=1):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f'{name} 必须是至少 {minimum} 的整数')
    return value


def _path(value, base=None):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('文件或目录路径必须是非空字符串')
    path = Path(value).expanduser()
    if base is not None and not path.is_absolute():
        path = Path(base) / path
    return str(path.resolve())


@lru_cache(maxsize=8192)
def _capture_metadata(path, modified_ns, size):
    """Read original capture metadata; timestamps only invalidate this cache."""
    try:
        with Image.open(path) as image:
            _select_primary_frame(image)
            exif = image.getexif()
            nested = exif.get_ifd(34665) if 34665 in exif else {}
            raw = nested.get(36867, exif.get(36867))
        if raw is None:
            return None, None, None
        if isinstance(raw, bytes):
            raw = raw.decode('ascii')
        if not isinstance(raw, str):
            raise ValueError('DateTimeOriginal 不是字符串')
        raw = raw.strip().rstrip('\x00').strip()
        captured = datetime.strptime(raw, '%Y:%m:%d %H:%M:%S')
        if captured.strftime('%Y:%m:%d %H:%M:%S') != raw:
            raise ValueError('DateTimeOriginal 格式必须是 YYYY:MM:DD HH:MM:SS')
        return captured.isoformat(), captured.strftime('%m-%d'), None
    except Exception as exc:
        return None, None, f'无法读取 EXIF 拍摄日期: {exc}'


@lru_cache(maxsize=8192)
def _visual_metadata(path, modified_ns, size):
    """Return dimensions and a small difference hash for review hints."""
    try:
        with Image.open(path) as original:
            _select_primary_frame(original)
            width, height = original.size
            orientation = original.getexif().get(274, 1)
            if orientation in (5, 6, 7, 8):
                width, height = height, width
            original.draft('RGB', (256, 256))
            picture = ImageOps.exif_transpose(original).convert('L')
            sample = picture.resize((9, 8))
            pixels = list(sample.getdata())
        bits = 0
        for row in range(8):
            for column in range(8):
                bits = (bits << 1) | (pixels[row * 9 + column] > pixels[row * 9 + column + 1])
        return width, height, f'{bits:016x}'
    except Exception:
        return None, None, None


def _photo_groups(photos):
    """Annotate short capture bursts and visually similar clusters."""
    dated = sorted(
        ((datetime.fromisoformat(photo['captured_at']), index) for index, photo in enumerate(photos)
         if photo['captured_at']),
        key=lambda item: item[0],
    )
    burst_groups, current = [], []
    for captured, index in dated:
        if current and (captured - current[-1][0]).total_seconds() > 15:
            if len(current) > 1:
                burst_groups.append(current)
            current = []
        current.append((captured, index))
    if len(current) > 1:
        burst_groups.append(current)
    for number, group in enumerate(burst_groups, 1):
        for _, index in group:
            photos[index]['burst_group'] = f'burst-{number}'
            photos[index]['burst_size'] = len(group)

    parent = list(range(len(photos)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left, right):
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left

    for position, (captured, left) in enumerate(dated):
        first = photos[left]
        if not first.get('visual_hash'):
            continue
        for other_captured, right in dated[position + 1:]:
            if (other_captured - captured).total_seconds() > 300:
                break
            second = photos[right]
            if not second.get('visual_hash'):
                continue
            first_ratio = (first.get('width') or 1) / (first.get('height') or 1)
            second_ratio = (second.get('width') or 1) / (second.get('height') or 1)
            if abs(first_ratio - second_ratio) / max(first_ratio, second_ratio) > .1:
                continue
            distance = (int(first['visual_hash'], 16) ^ int(second['visual_hash'], 16)).bit_count()
            if distance <= 10:
                union(left, right)
    clusters = {}
    for index in range(len(photos)):
        clusters.setdefault(find(index), []).append(index)
    similar_groups = [indices for indices in clusters.values() if len(indices) > 1]
    similar_groups.sort(key=lambda indices: min(indices))
    for number, indices in enumerate(similar_groups, 1):
        for index in indices:
            photos[index]['similar_group'] = f'similar-{number}'
            photos[index]['similar_size'] = len(indices)


def scan_photos(directory):
    """List photos with capture metadata and non-destructive review hints."""
    if directory is None or not str(directory).strip():
        raise ValueError('请先选择照片目录')
    root = Path(directory).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f'照片目录不存在: {root}')
    photos = []
    candidates = []
    for path in root.rglob('*'):
        relative = path.relative_to(root)
        if any(part.startswith('.') for part in relative.parts):
            continue
        if path.is_file() and path.suffix.lower() in EXTENSIONS:
            candidates.append((relative, path))
    for relative, path in sorted(candidates, key=lambda item: (item[0].as_posix().casefold(), item[0].as_posix())):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
            captured, month_day, error = _capture_metadata(str(path.resolve()), stat.st_mtime_ns, stat.st_size)
            width, height, visual_hash = _visual_metadata(str(path.resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError as exc:
            captured, month_day, error = None, None, f'无法读取 EXIF 拍摄日期: {exc}'
            width, height, visual_hash = None, None, None
        photos.append(dict(path=str(path.resolve()), name=relative.as_posix(), captured_at=captured,
                           month_day=month_day, exif_error=error, width=width, height=height,
                           visual_hash=visual_hash, burst_group=None, burst_size=0,
                           similar_group=None, similar_size=0))
    _photo_groups(photos)
    return photos


def _path_list(value, base, name):
    if not isinstance(value, list):
        raise ValueError(f'{name} 必须是路径数组')
    return list(dict.fromkeys(_path(item, base) for item in value))


def _photo(value, default_fit, base=None):
    _object(value, {'path', 'fit', 'focus', 'zoom'}, '照片配置')
    source = _path(value.get('path'), base)
    if not Path(source).is_file():
        raise ValueError(f'照片不存在: {source}')
    if Path(source).suffix.lower() not in EXTENSIONS:
        raise ValueError(f'不支持的照片扩展名: {source}')
    fit = value.get('fit', default_fit)
    if fit not in ('auto', 'cover', 'contain'):
        raise ValueError('fit 必须是 auto、cover 或 contain')
    focus = value.get('focus', [0.5, 0.5])
    if not isinstance(focus, (list, tuple)) or len(focus) != 2 or any(
        isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in focus
    ):
        raise ValueError('focus 必须是两个 0 到 1 之间的数')
    zoom = value.get('zoom', 1)
    if isinstance(zoom, bool) or not isinstance(zoom, (int, float)) or not math.isfinite(zoom) or not 1 <= zoom <= 4:
        raise ValueError('zoom 必须介于 1 和 4 之间')
    if fit in ('auto', 'contain') and zoom != 1:
        raise ValueError('智能适配和完整显示模式不能放大裁切，请使用 zoom=1')
    return dict(path=source, fit=fit, focus=list(focus), zoom=zoom)


def resolve_config(config, allow_empty=False):
    """Resolve a calendar into explicit daily images; never silently fill gaps."""
    _object(config, {'version', 'photo_dir', 'start_date', 'end_date', 'orientation', 'fit', 'mapping_mode', 'photos_per_day', 'hold_days', 'font', 'dates', 'events', 'excluded_photos', 'unassigned_photos', 'photo_reviews', 'export_policy'}, '配置')
    if type(config.get('version', 1)) is not int or config.get('version', 1) != 1:
        raise ValueError('仅支持 version=1')
    start, end = _date(config.get('start_date')), _date(config.get('end_date'))
    if end < start:
        raise ValueError('结束日期不能早于开始日期')
    orientation = config.get('orientation', 'portrait')
    fit = config.get('fit', 'auto')
    mode = config.get('mapping_mode', 'strict')
    if orientation not in ('portrait', 'landscape'):
        raise ValueError('orientation 必须是 portrait 或 landscape')
    if fit not in ('auto', 'cover', 'contain') or mode not in ('strict', 'cycle', 'hold', 'manual'):
        raise ValueError('无效 fit 或 mapping_mode')
    per_day = _integer(config.get('photos_per_day', 1), 'photos_per_day')
    hold_days = _integer(config.get('hold_days', 1), 'hold_days')
    manual, events = config.get('dates', {}), config.get('events', {})
    if not isinstance(manual, dict) or not isinstance(events, dict):
        raise ValueError('dates 和 events 必须是对象')
    for key in set(manual) | set(events):
        if not start <= _date(key) <= end:
            raise ValueError(f'配置日期超出生成范围: {key}')
    normalized_events = {}
    for key, event in events.items():
        _object(event, {'text', 'color'}, f'{key} 彩蛋')
        text = event.get('text')
        if not isinstance(text, str) or not text.strip() or len(text) > 40 or any(ord(c) < 32 for c in text):
            raise ValueError(f'{key} 彩蛋必须是 1–40 个字符的单行文字')
        color = event.get('color', 'red')
        if not isinstance(color, str) or color not in COLORS:
            raise ValueError(f'{key} 彩蛋颜色必须是 black/red/blue/green')
        normalized_events[key] = dict(text=text.strip(), color=color)
    photo_dir = _path(config['photo_dir']) if config.get('photo_dir') else None
    excluded = _path_list(config.get('excluded_photos', []), photo_dir, 'excluded_photos')
    unassigned = _path_list(config.get('unassigned_photos', []), photo_dir, 'unassigned_photos')
    reviews = config.get('photo_reviews', {})
    if not isinstance(reviews, dict):
        raise ValueError('photo_reviews 必须是对象')
    normalized_reviews = {}
    for source, review in reviews.items():
        path = _path(source, photo_dir)
        _object(review, {'favorite', 'required'}, f'{path} 筛选标记')
        favorite, required = review.get('favorite', False), review.get('required', False)
        if type(favorite) is not bool or type(required) is not bool:
            raise ValueError('收藏和必选标记必须是布尔值')
        if favorite or required:
            normalized_reviews[path] = {'favorite': favorite, 'required': required}
    policy = config.get('export_policy', 'require_all')
    if policy not in ('require_all', 'assigned_only'):
        raise ValueError('export_policy 必须是 require_all 或 assigned_only')
    pool = [p for p in scan_photos(photo_dir) if p['path'] not in excluded] if photo_dir else []
    font = _path(config['font']) if config.get('font') else str(DEFAULT_FONT)
    normalized = dict(version=1, photo_dir=photo_dir, start_date=start.isoformat(), end_date=end.isoformat(), orientation=orientation,
                      fit=fit, mapping_mode=mode, photos_per_day=per_day, hold_days=hold_days, font=font, dates={}, events=normalized_events, excluded_photos=excluded,
                      unassigned_photos=unassigned, photo_reviews=normalized_reviews, export_policy=policy)
    entries, warnings, empty_dates = [], [], []
    if photo_dir:
        root = Path(photo_dir)
        unsupported = sorted(
            p.relative_to(root).as_posix() for p in root.rglob('*')
            if p.is_file()
            and not any(part.startswith('.') for part in p.relative_to(root).parts)
            and p.suffix.lower() not in EXTENSIONS
        )
        if unsupported:
            warnings.append(
                f'已跳过 {len(unsupported)} 个不支持的文件（仅支持 JPEG（含 MPO 主照片）/PNG/静态 BMP）: '
                + '、'.join(unsupported)
            )
    did_cycle = False
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        key = day.isoformat()
        if key in manual:
            supplied = manual[key]
            if not isinstance(supplied, list):
                raise ValueError(f'{key} 照片配置必须是数组')
            photos = []
            for item in supplied:
                _object(item, {'path', 'fit', 'focus', 'zoom'}, '照片配置')
                if _path(item.get('path'), photo_dir) not in excluded:
                    photos.append(_photo(item, fit, photo_dir))
        elif mode == 'manual':
            photos = []
        else:
            # A manual replacement never shifts photos assigned to later dates.
            group = offset // hold_days if mode == 'hold' else offset
            indices = [group * per_day + i for i in range(per_day)]
            if not pool or (mode != 'cycle' and max(indices) >= len(pool)):
                raise ValueError(f'{key} 照片数量不足，请补充照片、手工指定，或明确选择 cycle 循环模式')
            photos = [_photo(dict(path=pool[i % len(pool)]['path']), fit) for i in indices]
            did_cycle = did_cycle or (mode == 'cycle' and max(indices) >= len(pool))
        if not photos:
            empty_dates.append(key)
            if not allow_empty and policy == 'require_all':
                raise ValueError(f'{key} 必须指定至少一张照片；可保存草稿或明确选择 assigned_only 仅导出已分配日期')
        normalized['dates'][key] = photos
        for index, photo in enumerate(photos, 1):
            entries.append(dict(date=key, index=index, filename=f'{day:%Y%m%d}-{index}.bmp', source=photo['path'],
                                fit=photo['fit'], focus=photo['focus'], zoom=photo['zoom'], event=normalized_events.get(key)))
    if did_cycle:
        warnings.append('已按明确选择的 cycle 模式循环使用照片。')
    warnings.append('YYYYMMDD-编号.bmp 超过 8.3 短文件名限制；固件必须启用长文件名并按数字编号读取。')
    assigned = {entry['source'] for entry in entries}
    normalized['unassigned_photos'] = [path for path in unassigned if path not in assigned and path not in excluded]
    if not entries and not allow_empty:
        raise ValueError('没有已分配照片，无法导出')
    return dict(config=normalized, entries=entries, warnings=warnings, empty_dates=empty_dates)


def initialize_exif(config):
    """Rebuild a frozen month/day mapping, retaining exclusions and visual settings."""
    if not isinstance(config, dict) or not config.get('photo_dir'):
        raise ValueError('EXIF 初始化需要指定照片目录 photo_dir')
    draft = dict(config, mapping_mode='manual', dates={}, unassigned_photos=[])
    resolved = resolve_config(draft, allow_empty=True)
    normalized = resolved['config']
    pool = scan_photos(normalized['photo_dir']) if normalized['photo_dir'] else []
    excluded = set(normalized['excluded_photos'])
    available = [photo for photo in pool if photo['path'] not in excluded]
    available.sort(key=lambda p: (p['captured_at'] or '', p['name'].casefold(), p['name']))
    by_month_day = {}
    for photo in available:
        by_month_day.setdefault(photo['month_day'], []).append(photo)
    matched, unassigned = set(), []
    for key in normalized['dates']:
        photos = by_month_day.get(key[5:], [])
        normalized['dates'][key] = [dict(path=p['path']) for p in photos]
        matched.update(p['path'] for p in photos)
    for photo in available:
        if photo['path'] in matched:
            continue
        reason = photo['exif_error'] or ('缺少 EXIF DateTimeOriginal 拍摄日期' if not photo['captured_at']
                                       else '拍摄月日不在目标日期范围内')
        unassigned.append(dict(path=photo['path'], name=photo['name'], reason=reason,
                               captured_at=photo['captured_at']))
    normalized['unassigned_photos'] = [photo['path'] for photo in unassigned]
    result = resolve_config(normalized, allow_empty=True)
    if unassigned:
        result['warnings'].append(f'{len(unassigned)} 张照片未分配，请手工指定日期或弃用。')
    result['report'] = dict(matched_photos=len(matched), assignments=len(result['entries']),
                            unassigned_photos=unassigned, excluded_photos=len(excluded))
    return result


def _load_photo(path):
    try:
        with Image.open(path) as original:
            if original.format not in ('JPEG', 'MPO', 'PNG', 'BMP'):
                raise ValueError(f'不支持的图片格式: {original.format}')
            _select_primary_frame(original)
            original.load()
            image = ImageOps.exif_transpose(original)
            icc = image.info.get('icc_profile')
            alpha = image.convert('RGBA').getchannel('A') if 'A' in image.getbands() or 'transparency' in image.info else None
            if icc:
                try:
                    source_profile = ImageCms.ImageCmsProfile(BytesIO(icc))
                    working = image if image.mode in ('RGB', 'CMYK', 'LAB', 'L') else image.convert('RGB')
                    image = ImageCms.profileToProfile(working, source_profile, ImageCms.createProfile('sRGB'), outputMode='RGB')
                except Exception as exc:
                    raise ValueError('ICC 色彩配置无法转换为 sRGB') from exc
            else:
                image = image.convert('RGB')
            if alpha is not None:
                background = Image.new('RGB', image.size, 'white')
                background.paste(image, mask=alpha)
                image = background
            return image.copy()
    except Exception as exc:
        raise ValueError(f'无法读取照片 {path}: {exc}') from exc


@lru_cache(maxsize=16)
def _characters(font_path, modified_ns):
    with TTFont(font_path) as font:
        return frozenset((font.getBestCmap() or {}).keys())


def _font(path, size, text):
    path = Path(path)
    if not path.is_file():
        raise ValueError(f'字体文件不存在: {path}')
    try:
        cmap = _characters(str(path), path.stat().st_mtime_ns)
        missing = sorted({c for c in text if ord(c) not in cmap})
        if missing:
            raise ValueError(f'字体缺少字符: {" ".join(missing)}')
        return ImageFont.truetype(str(path), size=size)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f'字体无法加载: {path}: {exc}') from exc


def _dimensions(orientation):
    if orientation == 'portrait':
        return 480, 800, 640
    if orientation == 'landscape':
        return 800, 480, 360
    raise ValueError('无效方向')


def _fit_label(text, size, max_width, max_height, font_path, min_size=None):
    minimum = size if min_size is None else min_size
    for current in range(size, minimum - 1, -1):
        font = _font(font_path, current, text)
        bounds = font.getbbox(text)
        left, top, right, bottom = bounds
        if right - left <= max_width and bottom - top <= max_height:
            return font, bounds
    raise ValueError(f'文字超出日期栏可用空间，请缩短: {text}')


def _draw_fitted_label(canvas, text, position, font, bounds, color='black'):
    x, y = position
    left, top, _, _ = bounds
    # Draw in a binary mask so Chinese strokes never inherit photo dithering.
    mask = Image.new('1', canvas.size)
    ImageDraw.Draw(mask).text((x - left, y - top), text, font=font, fill=1)
    canvas.paste(COLORS[color], mask=mask)


def _draw_label(canvas, text, position, size, max_width, max_height, font_path, color='black', min_size=None,
                align='left'):
    x, y = position
    font, bounds = _fit_label(text, size, max_width, max_height, font_path, min_size)
    width = bounds[2] - bounds[0]
    if align == 'center':
        x += (max_width - width) // 2
    _draw_fitted_label(canvas, text, (x, y), font, bounds, color)


def _draw_date_cluster(band, day, area, font_path, sizes):
    x, y, width, height = area
    day_text = f'{day.day:02d}'
    month_text = f'{day.year}年{day.month}月'
    weekday_text = WEEKDAYS[day.weekday()]
    day_font, day_bounds = _fit_label(day_text, sizes[0], 125, 88, font_path)
    month_font, month_bounds = _fit_label(month_text, sizes[1], width, 33, font_path)
    weekday_font, weekday_bounds = _fit_label(weekday_text, sizes[2], width, 38, font_path)
    day_width, day_height = day_bounds[2] - day_bounds[0], day_bounds[3] - day_bounds[1]
    month_width, month_height = month_bounds[2] - month_bounds[0], month_bounds[3] - month_bounds[1]
    weekday_width, weekday_height = weekday_bounds[2] - weekday_bounds[0], weekday_bounds[3] - weekday_bounds[1]
    detail_gap = 9
    detail_width = max(month_width, weekday_width)
    detail_height = month_height + detail_gap + weekday_height
    column_gap = 34
    cluster_width = day_width + column_gap + detail_width
    cluster_height = max(day_height, detail_height)
    cluster_x = x + (width - cluster_width) // 2
    cluster_y = y + (height - cluster_height) // 2
    _draw_fitted_label(band, day_text, (cluster_x, cluster_y + (cluster_height - day_height) // 2),
                       day_font, day_bounds)
    detail_x = cluster_x + day_width + column_gap
    detail_y = cluster_y + (cluster_height - detail_height) // 2
    _draw_fitted_label(band, month_text, (detail_x, detail_y), month_font, month_bounds)
    _draw_fitted_label(band, weekday_text, (detail_x, detail_y + month_height + detail_gap),
                       weekday_font, weekday_bounds)


def _calendar_band(entry, orientation, font_path):
    width, height, photo_height = _dimensions(orientation)
    band = Image.new('RGB', (width, height - photo_height), 'white')
    day = _date(entry['date'])
    event = entry.get('event')
    if orientation == 'portrait':
        _draw_date_cluster(band, day, (24, 14 if event else 0, width - 48, 88 if event else band.height),
                           font_path, (88, 27, 30))
        if event:
            _draw_label(band, event['text'], (24, 119), 25, width - 48, 31, font_path,
                        event['color'], min_size=20, align='center')
    else:
        date_width = 376 if event else width - 48
        _draw_date_cluster(band, day, (24, 0, date_width - 24, band.height), font_path, (80, 25, 29))
        if event:
            _draw_label(band, event['text'], (400, 46), 25, width - 424, 40, font_path,
                        event['color'], min_size=20, align='center')
    return band


def _effective_fit(image, size, fit):
    if fit != 'auto':
        return fit
    source_ratio = image.width / image.height
    target_ratio = size[0] / size[1]
    # Preserve the whole image when cover would discard more than 25% of one axis.
    return 'cover' if min(source_ratio / target_ratio, target_ratio / source_ratio) >= 0.75 else 'contain'


def _crop(image, size, fit, focus, zoom):
    width, height = size
    fit = _effective_fit(image, size, fit)
    if fit == 'contain':
        thumb = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
        result = Image.new('RGB', size, 'white')
        result.paste(thumb, (round((width - thumb.width) * focus[0]), round((height - thumb.height) * focus[1])))
        return result
    scale = max(width / image.width, height / image.height) * zoom
    crop_width, crop_height = width / scale, height / scale
    left = (image.width - crop_width) * focus[0]
    top = (image.height - crop_height) * focus[1]
    return image.resize(size, Image.Resampling.LANCZOS, box=(left, top, left + crop_width, top + crop_height))


def render_entry(entry, orientation='portrait', font=None):
    """Render the final RGB six-color image, with photo-only error diffusion."""
    width, height, photo_height = _dimensions(orientation)
    image = _load_photo(entry['source'])
    photo = _crop(image, (width, photo_height), entry.get('fit', 'cover'), entry.get('focus', [0.5, 0.5]), entry.get('zoom', 1))
    band = _calendar_band(entry, orientation, font or DEFAULT_FONT)
    palette = Image.new('P', (1, 1))
    palette.putpalette([channel for rgb in PALETTE for channel in rgb] + list(PALETTE[0]) * (256 - len(PALETTE)))
    result = Image.new('RGB', (width, height), 'white')
    result.paste(photo.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG).convert('RGB'), (0, 0))
    result.paste(band, (0, photo_height))
    return result


def preflight(resolved):
    """Validate all distinct source files and every distinct calendar text layout."""
    config = resolved['config']
    width, _, photo_height = _dimensions(config['orientation'])
    warnings = list(resolved.get('warnings', []))
    for source in sorted({item['source'] for item in resolved['entries']}):
        image = _load_photo(source)
        if image.width < width or image.height < photo_height:
            warnings.append(f'照片分辨率可能不足，需要放大或留白: {source} ({image.width}×{image.height})')
    seen = set()
    for entry in resolved['entries']:
        event = entry.get('event')
        key = (entry['date'], event['text'] if event else '', event['color'] if event else '')
        if key not in seen:
            _calendar_band(entry, config['orientation'], config['font'])
            seen.add(key)
    return warnings


def validate_bmp(path):
    """Check the exact BMP transport contract, including every decoded pixel."""
    data = path if isinstance(path, bytes) else Path(path).read_bytes()
    if len(data) < 54 or data[:2] != b'BM':
        raise ValueError('不是有效的 BMP 文件')
    size, reserved1, reserved2, offset = struct.unpack_from('<IHHI', data, 2)
    dib, width, height, planes, bits, compression, payload = struct.unpack_from('<IiiHHII', data, 14)
    if reserved1 or reserved2 or offset != 54 or dib != 40 or planes != 1 or bits != 24 or compression != 0:
        raise ValueError('BMP 必须使用 54 字节标准头、24 位、无压缩格式')
    if (width, height) not in ((480, 800), (800, 480)):
        raise ValueError('BMP 必须是正高度 480×800 或 800×480')
    expected_payload = ((width * 3 + 3) // 4) * 4 * height
    if size != len(data) or len(data) != 54 + expected_payload or payload not in (0, expected_payload):
        raise ValueError('BMP 文件长度或像素数据长度不一致')
    with Image.open(BytesIO(data)) as image:
        image.load()
        colors = image.convert('RGB').getcolors(maxcolors=7)
    if colors is None or any(rgb not in PALETTE for _, rgb in colors):
        raise ValueError('BMP 包含设备六色以外的像素')
    return dict(width=width, height=height, bits=bits, colors=sorted([list(rgb) for _, rgb in colors]),
                size=len(data), sha256=hashlib.sha256(data).hexdigest())
