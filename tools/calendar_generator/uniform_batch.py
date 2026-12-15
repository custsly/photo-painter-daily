"""Redistribute surplus calendar photos so each day has one or two photos.

Run with ``uv run python -m tools.calendar_generator.uniform_batch --help``.
The input photographs are never modified or copied.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from copy import deepcopy
from datetime import date
from pathlib import Path

from .core import resolve_config


def build_uniform_schedule(config: dict, swaps: list[tuple[str, str]] | None = None) -> tuple[dict, dict]:
    """Keep each day's first photo and minimize total movement of surplus photos."""
    result = deepcopy(config)
    dates = result['dates']
    days = sorted(dates, key=date.fromisoformat)
    if not days or any(not dates[day] for day in days):
        raise ValueError('均匀编排要求每个日期原本至少有一张照片')
    if any(not isinstance(entry, dict) or not entry.get('path')
           for pictures in dates.values() for entry in pictures):
        raise ValueError('照片条目缺少路径')
    original_paths = [entry['path'] for pictures in dates.values() for entry in pictures]
    if len(original_paths) != len(set(original_paths)):
        raise ValueError('照片存在重复路径')

    swaps = swaps or []
    for first, second in swaps:
        if first not in dates or second not in dates or first == second:
            raise ValueError(f'无效的首张照片互换日期：{first}, {second}')
        dates[first][0], dates[second][0] = dates[second][0], dates[first][0]
    fixed = {day: pictures[0]['path'] for day, pictures in dates.items()}
    donors = [(date.fromisoformat(day), entry) for day in days for entry in dates[day][2:]]
    targets = [date.fromisoformat(day) for day in days if len(dates[day]) == 1]
    if len(donors) > len(targets):
        raise ValueError('富余照片超过单张日期容量，无法做到每天最多两张')

    # Ordered matching on a line minimizes total absolute calendar-day distance.
    # Distance dominates the secondary preference for borrowing from later days.
    count, capacity = len(donors), len(targets)
    impossible = 10**15
    score = [[impossible] * (capacity + 1) for _ in range(count + 1)]
    score[0] = [0] * (capacity + 1)
    for donor_index in range(1, count + 1):
        source_day = donors[donor_index - 1][0]
        for target_index in range(donor_index, capacity + 1):
            target_day = targets[target_index - 1]
            distance = abs((source_day - target_day).days)
            cost = distance * (count + 1) + int(source_day < target_day)
            score[donor_index][target_index] = min(
                score[donor_index][target_index - 1],
                score[donor_index - 1][target_index - 1] + cost,
            )
    moves = []
    donor_index, target_index = count, capacity
    while donor_index:
        if score[donor_index][target_index] == score[donor_index][target_index - 1]:
            target_index -= 1
            continue
        source_day, entry = donors[donor_index - 1]
        target_day = targets[target_index - 1]
        dates[source_day.isoformat()].remove(entry)
        dates[target_day.isoformat()].append(entry)
        moves.append({'from_date': source_day.isoformat(),
                      'to_date': target_day.isoformat(),
                      'shift_days': abs((source_day - target_day).days),
                      'source_photo': entry['path']})
        donor_index -= 1
        target_index -= 1
    moves.reverse()

    assigned = [entry['path'] for pictures in dates.values() for entry in pictures]
    if (Counter(assigned) != Counter(original_paths)
            or any(not pictures or len(pictures) > 2 for pictures in dates.values())
            or any(pictures[0]['path'] != fixed[day] for day, pictures in dates.items())):
        raise ValueError('编排结果存在照片遗漏、重复或日期容量错误')
    distribution = Counter(len(pictures) for pictures in dates.values())
    plan = {'preserved_daily_first_photo': True,
            'first_photo_swaps': [{'first': first, 'second': second} for first, second in swaps],
            'days_with_one_photo': distribution[1],
            'days_with_two_photos': distribution[2],
            'photo_count': len(original_paths),
            'redistributed_photo_count': len(moves),
            'total_shift_days': sum(move['shift_days'] for move in moves),
            'maximum_shift_days': max((move['shift_days'] for move in moves), default=0),
            'moves': moves}
    return result, plan


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path, help='现有日历编排 JSON')
    parser.add_argument('--config-output', required=True, type=Path, help='新配置文件，须与照片位于同一文件系统')
    parser.add_argument('--plan-output', required=True, type=Path, help='新调剂记录，须与照片位于同一文件系统')
    parser.add_argument('--swap-first', nargs=2, action='append', default=[],
                        metavar=('DATE_A', 'DATE_B'), help='可选：互换两个日期的首张照片')
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    revised, plan = build_uniform_schedule(config, [tuple(pair) for pair in args.swap_first])
    if args.config_output.exists() or args.plan_output.exists():
        raise ValueError('配置或计划文件已存在，请选择新文件名')
    source_dir = Path(config['photo_dir']).expanduser().resolve()
    for output in (args.config_output, args.plan_output):
        if output.parent.resolve().stat().st_dev != source_dir.stat().st_dev:
            raise ValueError('配置和计划必须与照片位于同一文件系统')
    resolved = resolve_config(revised)
    if resolved['empty_dates'] or len(resolved['entries']) != plan['photo_count']:
        raise ValueError('生成配置没有完整覆盖日期或照片')
    for output, value in ((args.config_output, revised), (args.plan_output, plan)):
        with output.open('x', encoding='utf-8') as target:
            json.dump(value, target, ensure_ascii=False, indent=2)
            target.write('\n')
    print(json.dumps({key: value for key, value in plan.items() if key != 'moves'},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
