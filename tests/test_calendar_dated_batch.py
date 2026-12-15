from datetime import date
import json
import sys

from PIL import Image
import pytest

from tools.calendar_generator import dated_batch, uniform_batch
from tools.calendar_generator.dated_batch import build_dated_schedule


def photo(name, captured):
    return {'name': name, 'path': f'/external/photos/{name}', 'captured_at': captured}


def test_exact_year_then_nearest_spare_without_emptying_original_day():
    photos = [photo('a.jpg', '2025-09-21T10:00:00'),
              photo('b.jpg', '2025-09-21T11:00:00'),
              photo('c.jpg', '2025-09-21T12:00:00'),
              photo('d.jpg', '2025-09-23T10:00:00'),
              photo('e.jpg', '2025-09-23T11:00:00')]
    config, plan = build_dated_schedule(photos, date(2026, 9, 21), date(2026, 9, 24), {})
    assert 'a.jpg' in [item['path'].rsplit('/', 1)[-1] for item in config['dates']['2026-09-21']]
    assert 'd.jpg' in [item['path'].rsplit('/', 1)[-1] for item in config['dates']['2026-09-23']]
    assert all(config['dates'].values())
    assert sorted(item['path'] for entries in config['dates'].values() for item in entries) == sorted(p['path'] for p in photos)
    assert len(plan['moves']) == 2


def test_nearest_overall_avoids_far_away_fallback():
    photos = [photo(f'early-{i}.jpg', f'2025-01-01T0{i}:00:00') for i in range(1, 5)]
    photos += [photo('late-a.jpg', '2025-01-05T10:00:00'),
               photo('late-b.jpg', '2025-01-05T11:00:00')]
    config, plan = build_dated_schedule(photos, date(2026, 1, 1), date(2026, 1, 5), {})
    assert all(config['dates'].values())
    assert 'late-a.jpg' in [item['path'].rsplit('/', 1)[-1] for item in config['dates']['2026-01-05']]
    assert plan['total_shift_days'] <= 4


def test_missing_exif_requires_explicit_override():
    undated = photo('undated.png', None)
    with pytest.raises(ValueError, match='缺少 EXIF'):
        build_dated_schedule([undated], date(2027, 5, 7), date(2027, 5, 7), {})
    config, plan = build_dated_schedule([undated], date(2027, 5, 7), date(2027, 5, 7),
                                        {'undated.png': date(2026, 5, 7)})
    assert config['dates']['2027-05-07'] == [{'path': '/external/photos/undated.png'}]
    assert plan['override_capture_dates'] == {'undated.png': '2026-05-07'}


def test_full_date_not_just_month_and_day():
    with pytest.raises(ValueError, match='不在目标范围'):
        build_dated_schedule([photo('old.jpg', '2024-09-21T10:00:00')],
                             date(2026, 9, 21), date(2026, 9, 21), {})


def test_batch_commands_use_selected_local_directories(tmp_path, monkeypatch):
    photos = tmp_path / 'sample photos'
    reports = tmp_path / '编排记录'
    photos.mkdir()
    reports.mkdir()
    source = photos / 'sample.png'
    Image.new('RGB', (10, 10), 'green').save(source)
    original = source.read_bytes()
    config = reports / 'dated.json'
    plan = reports / 'plan.json'
    monkeypatch.setattr(sys, 'argv', [
        'dated_batch', '--photo-dir', str(photos), '--override', 'sample.png=2026-01-01',
        '--start-date', '2027-01-01', '--end-date', '2027-01-01',
        '--config-output', str(config), '--plan-output', str(plan),
    ])
    dated_batch.main()
    assert json.loads(plan.read_text(encoding='utf-8'))['photo_count'] == 1

    revised = reports / 'uniform.json'
    audit = reports / 'audit.json'
    monkeypatch.setattr(sys, 'argv', [
        'uniform_batch', '--config', str(config),
        '--config-output', str(revised), '--plan-output', str(audit),
    ])
    uniform_batch.main()
    assert json.loads(revised.read_text(encoding='utf-8'))['dates'] == {
        '2027-01-01': [{'path': str(source.resolve())}]}
    assert json.loads(audit.read_text(encoding='utf-8'))['days_with_one_photo'] == 1
    with pytest.raises(ValueError, match='已存在'):
        uniform_batch.main()
    assert source.read_bytes() == original
    assert list(photos.iterdir()) == [source]
