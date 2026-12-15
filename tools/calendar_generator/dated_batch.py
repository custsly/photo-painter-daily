"""Build a full daily batch from exact capture dates, then reassign spare photos.

Run with ``uv run python -m tools.calendar_generator.dated_batch --help``.
Original files remain untouched. This script only writes a calendar config and
an assignment audit; image generation uses the existing CLI ``generate`` command.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from .core import scan_photos


def _next_year(day: date) -> date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError as exc:
        raise ValueError(f'{day} 的下一年没有对应日期，请单独指定') from exc


def build_dated_schedule(photos: list[dict], start: date, end: date,
                         overrides: dict[str, date],
                         photo_dir: Path | None = None) -> tuple[dict, dict]:
    """Assign each photo once; preserve one exact-date photo before gap filling."""
    if end < start:
        raise ValueError('结束日期不能早于开始日期')
    days = [start + timedelta(days=offset) for offset in range((end - start).days + 1)]
    day_set = set(days)
    groups: dict[date, list[dict]] = defaultdict(list)
    names: set[str] = set()
    used_overrides: set[str] = set()
    for photo in photos:
        name = photo['name']
        if name in names:
            raise ValueError(f'重复文件名：{name}')
        names.add(name)
        captured = photo.get('captured_at')
        if name in overrides:
            if captured is not None:
                raise ValueError(f'已有 EXIF 拍摄日期，不能覆盖：{name}')
            source_day = overrides[name]
            used_overrides.add(name)
        elif captured is not None:
            source_day = datetime.fromisoformat(captured).date()
        else:
            raise ValueError(f'缺少 EXIF 拍摄日期且未指定日期：{name}')
        target = _next_year(source_day)
        if target not in day_set:
            raise ValueError(f'拍摄日期不在目标范围内：{name} ({source_day})')
        groups[target].append({'path': photo['path'], 'name': name,
                               'source_date': source_day.isoformat(),
                               'captured_at': captured or ''})
    if set(overrides) != used_overrides:
        raise ValueError(f'日期指定的照片不存在：{sorted(set(overrides) - used_overrides)}')
    if not photos:
        raise ValueError('照片目录为空')
    for day in days:
        groups[day].sort(key=lambda item: (item['captured_at'], item['name'].casefold(), item['name']))
    original_count = {day: len(groups[day]) for day in days}
    empty_days = [day for day in days if not groups[day]]
    # An exact-date day's first photo is fixed. Every other photo is one spare
    # unit that may fill an empty day; no source date is ever made empty.
    spares = [(day, item) for day in days for item in groups[day][1:]]
    if len(spares) < len(empty_days):
        raise ValueError(f'富余照片不足：空白 {len(empty_days)} 天，可调 {len(spares)} 张')

    # Optimal ordered matching on a line. Absolute day distance is primary;
    # when total distances tie, prefer taking a photo from a later date.
    # A non-crossing optimum always exists for absolute distance.
    count, capacity = len(empty_days), len(spares)
    impossible = 10**15
    score = [[impossible] * (capacity + 1) for _ in range(count + 1)]
    score[0] = [0] * (capacity + 1)
    for target_index in range(1, count + 1):
        target = empty_days[target_index - 1]
        for spare_index in range(target_index, capacity + 1):
            donor = spares[spare_index - 1][0]
            distance = abs((donor - target).days)
            move_cost = distance * (count + 1) + int(donor < target)
            skip = score[target_index][spare_index - 1]
            take = score[target_index - 1][spare_index - 1] + move_cost
            score[target_index][spare_index] = min(skip, take)
    if score[count][capacity] == impossible:
        raise ValueError('无法为全部空白日期安排富余照片')
    assignments = []
    target_index, spare_index = count, capacity
    while target_index:
        if score[target_index][spare_index] == score[target_index][spare_index - 1]:
            spare_index -= 1
            continue
        assignments.append((empty_days[target_index - 1], *spares[spare_index - 1]))
        target_index -= 1
        spare_index -= 1
    moves = []
    for target, donor, item in reversed(assignments):
        groups[donor].remove(item)
        groups[target].append(item)
        moves.append({'target_date': target.isoformat(), 'from_date': donor.isoformat(),
                      'original_capture_date': item['source_date'], 'file': item['name'],
                      'path': item['path'],
                      'direction': 'later' if donor > target else 'previous',
                      'shift_days': abs((donor - target).days)})

    assert all(groups[day] for day in days)
    assigned = [item['path'] for day in days for item in groups[day]]
    if len(assigned) != len(photos) or len(set(assigned)) != len(photos):
        raise ValueError('照片分配存在重复或遗漏')
    config = {'version': 1, 'photo_dir': str(photo_dir or Path(photos[0]['path']).parent),
              'start_date': start.isoformat(), 'end_date': end.isoformat(),
              'orientation': 'portrait', 'fit': 'auto', 'mapping_mode': 'manual',
              'export_policy': 'require_all',
              'dates': {day.isoformat(): [{'path': item['path']} for item in groups[day]]
                        for day in days}}
    plan = {'start_date': start.isoformat(), 'end_date': end.isoformat(),
            'matching': 'target date minus one year equals EXIF DateTimeOriginal date',
            'gap_filling': 'minimum total shift days; original-date first photo fixed; later wins ties',
            'photo_count': len(photos), 'day_count': len(days),
            'initial_photo_days': sum(count > 0 for count in original_count.values()),
            'initial_empty_days': sum(count == 0 for count in original_count.values()),
            'moved_from_later': sum(item['direction'] == 'later' for item in moves),
            'moved_from_previous': sum(item['direction'] == 'previous' for item in moves),
            'total_shift_days': sum(item['shift_days'] for item in moves),
            'maximum_shift_days': max((item['shift_days'] for item in moves), default=0),
            'override_capture_dates': {name: day.isoformat() for name, day in overrides.items()},
            'moves': moves}
    return config, plan


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--photo-dir', required=True, type=Path)
    parser.add_argument('--start-date', required=True, type=date.fromisoformat)
    parser.add_argument('--end-date', required=True, type=date.fromisoformat)
    parser.add_argument('--override', action='append', default=[], metavar='NAME=YYYY-MM-DD')
    parser.add_argument('--config-output', required=True, type=Path, help='新配置文件，须与照片位于同一文件系统')
    parser.add_argument('--plan-output', required=True, type=Path, help='新调剂记录，须与新配置位于同一目录')
    args = parser.parse_args()
    overrides = {}
    for override in args.override:
        name, separator, value = override.rpartition('=')
        if not separator or not name:
            parser.error(f'无效日期指定：{override}')
        overrides[name] = date.fromisoformat(value)
    photo_dir = args.photo_dir.expanduser().resolve()
    photos = scan_photos(photo_dir)
    if any(Path(photo['path']).is_symlink() for photo in photos):
        raise ValueError('照片目录包含符号链接')
    config, plan = build_dated_schedule(photos, args.start_date, args.end_date, overrides,
                                        photo_dir)
    if args.config_output.exists() or args.plan_output.exists():
        raise ValueError('配置或计划文件已存在，请选择新文件名')
    if args.config_output.parent.resolve() != args.plan_output.parent.resolve():
        raise ValueError('配置和计划必须写入同一目录')
    output_dir = args.config_output.parent.resolve()
    if output_dir.stat().st_dev != photo_dir.stat().st_dev:
        raise ValueError('配置和计划必须与照片位于同一文件系统')
    from .core import resolve_config

    resolved = resolve_config(config)
    if resolved['empty_dates'] or len(resolved['entries']) != len(photos):
        raise ValueError('生成配置没有完整覆盖日期或照片')
    with args.config_output.open('x', encoding='utf-8') as target:
        json.dump(config, target, ensure_ascii=False, indent=2)
        target.write('\n')
    with args.plan_output.open('x', encoding='utf-8') as target:
        json.dump(plan, target, ensure_ascii=False, indent=2)
        target.write('\n')
    print(json.dumps({key: value for key, value in plan.items() if key != 'moves'},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
