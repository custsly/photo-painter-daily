"""Capture-date mapping never invents timestamps or silently fills draft gaps."""
from pathlib import Path

import pytest
from PIL import Image

from tools.calendar_generator.core import initialize_exif, resolve_config, scan_photos


def photo(root, name, captured=None, nested=True, changed=None):
    path = root / name
    exif = Image.Exif()
    if captured is not None:
        if nested:
            exif[34665] = {36867: captured}
        else:
            exif[36867] = captured
    if changed:
        exif[306] = changed
    Image.new('RGB', (10, 10), 'red').save(path, exif=exif)
    return str(path)


def config(root, start='2026-09-21', end='2027-09-21', **extra):
    return dict(photo_dir=str(root), start_date=start, end_date=end, **extra)


def test_nested_original_and_top_level(tmp_path):
    photo(tmp_path, 'nested.jpg', '2020:09:21 10:11:12')
    photo(tmp_path, 'top.jpg', '2021:09:21 13:14:15', nested=False)
    assert [(p['month_day'], p['captured_at']) for p in scan_photos(tmp_path)] == [
        ('09-21', '2020-09-21T10:11:12'), ('09-21', '2021-09-21T13:14:15')]


def test_scan_requires_directory_and_recurses_into_subdirectories(tmp_path):
    with pytest.raises(ValueError, match='选择照片目录'):
        scan_photos('')
    nested = tmp_path / '旅行' / '第一天'
    nested.mkdir(parents=True)
    photo(tmp_path, 'root.jpg')
    photo(nested, 'nested.jpg')
    hidden = tmp_path / '.cache'
    hidden.mkdir()
    photo(hidden, 'ignored.jpg')
    (nested / 'notes.txt').write_text('not a photo')
    assert [item['name'] for item in scan_photos(tmp_path)] == ['root.jpg', '旅行/第一天/nested.jpg']
    resolved = resolve_config(config(tmp_path, end='2026-09-21', mapping_mode='manual'), allow_empty=True)
    assert any(message.startswith('已跳过 1 个不支持的文件') for message in resolved['warnings'])


def test_nested_wins(tmp_path):
    path = tmp_path / 'both.jpg'
    exif = Image.Exif()
    exif[36867] = '2020:01:01 00:00:00'
    exif[34665] = {36867: '2021:02:02 01:02:03'}
    Image.new('RGB', (10, 10)).save(path, exif=exif)
    assert scan_photos(tmp_path)[0]['month_day'] == '02-02'


def test_no_fallback_and_invalid_metadata(tmp_path):
    photo(tmp_path, '20260921.jpg', changed='2026:09:21 01:00:00')
    photo(tmp_path, 'invalid.jpg', '2023:02:29 10:00:00')
    (tmp_path / 'broken.jpg').write_bytes(b'not an image')
    photos = {p['name']: p for p in scan_photos(tmp_path)}
    assert photos['20260921.jpg']['captured_at'] is None
    assert photos['20260921.jpg']['exif_error'] is None
    assert photos['invalid.jpg']['exif_error']
    assert photos['broken.jpg']['exif_error']
    result = initialize_exif(config(tmp_path))
    assert not result['entries']
    assert len(result['report']['unassigned_photos']) == 3


def test_cross_year_duplicate_dates_and_order(tmp_path):
    later = photo(tmp_path, 'a.jpg', '2024:09:21 10:00:00')
    first = photo(tmp_path, 'z.jpg', '2020:09:21 09:00:00')
    second = photo(tmp_path, 'b.jpg', '2024:09:21 10:00:00')
    result = initialize_exif(config(tmp_path, events={'2026-09-21': {'text': '秋游'}}))
    assert result['report']['matched_photos'] == 3
    assert result['report']['assignments'] == 6
    assert len(result['empty_dates']) == 364
    assert [e['source'] for e in result['entries']] == [first, later, second] * 2
    assert [e['filename'] for e in result['entries'][:3]] == [f'20260921-{i}.bmp' for i in range(1, 4)]
    assert result['config']['events']['2026-09-21']['text'] == '秋游'
    assert result['config']['mapping_mode'] == 'manual'
    assert resolve_config(result['config'], allow_empty=True) == {k: v for k, v in result.items() if k != 'report'}


def test_leap_day_never_moves(tmp_path):
    photo(tmp_path, 'leap.jpg', '2020:02:29 01:02:03')
    ordinary = initialize_exif(config(tmp_path, '2027-02-28', '2027-03-01'))
    assert not ordinary['entries']
    assert '不在目标日期范围' in ordinary['report']['unassigned_photos'][0]['reason']
    leap = initialize_exif(config(tmp_path, '2028-02-28', '2028-03-01'))
    assert [e['date'] for e in leap['entries']] == ['2028-02-29']


def test_exclusion_applies_to_manual_and_automatic_without_deleting(tmp_path):
    keep = photo(tmp_path, 'a.jpg', '2020:09:21 01:00:00')
    dropped = photo(tmp_path, 'b.jpg', '2020:09:21 02:00:00')
    options = config(tmp_path, end='2026-09-22', excluded_photos=['b.jpg', 'missing.jpg'])
    result = initialize_exif(options)
    assert [e['source'] for e in result['entries']] == [keep]
    assert result['report']['excluded_photos'] == 2
    assert Path(dropped).exists()
    manual = resolve_config(dict(options, mapping_mode='manual', dates={'2026-09-21': [{'path': 'b.jpg'}]}), allow_empty=True)
    assert not manual['entries']
    cycle = resolve_config(dict(options, mapping_mode='cycle'))
    assert [e['source'] for e in cycle['entries']] == [keep, keep]


def test_draft_roundtrip_and_strict_export(tmp_path):
    path = photo(tmp_path, 'a.jpg')
    draft = config(tmp_path, end='2026-09-22', mapping_mode='manual',
                   dates={'2026-09-21': [{'path': path}]}, unassigned_photos=['gone.jpg'])
    resolved = resolve_config(draft, allow_empty=True)
    assert resolved['empty_dates'] == ['2026-09-22']
    assert resolve_config(resolved['config'], allow_empty=True) == resolved
    with pytest.raises(ValueError, match='至少一张'):
        resolve_config(draft)
    sparse = resolve_config(dict(draft, export_policy='assigned_only'))
    assert len(sparse['entries']) == 1
    with pytest.raises(ValueError, match='没有已分配'):
        resolve_config(dict(draft, dates={}, export_policy='assigned_only'))
    with pytest.raises(ValueError, match='照片不存在'):
        resolve_config(dict(draft, dates={'2026-09-21': [{'path': 'missing.jpg'}]}), allow_empty=True)


def test_explicit_empty_never_auto_fills(tmp_path):
    photo(tmp_path, 'a.jpg')
    result = resolve_config(config(tmp_path, end='2026-09-22', mapping_mode='cycle', dates={'2026-09-21': []}), allow_empty=True)
    assert result['empty_dates'] == ['2026-09-21']
    assert len(result['entries']) == 1


@pytest.mark.parametrize('field,value', [('excluded_photos', 'a.jpg'), ('unassigned_photos', [123]),
                                         ('photo_reviews', []), ('export_policy', 'anything')])
def test_new_fields_are_strict(tmp_path, field, value):
    with pytest.raises(ValueError):
        resolve_config(config(tmp_path, mapping_mode='manual', **{field: value}), allow_empty=True)


def test_capture_scan_survives_visual_analysis_failure_and_cache_invalidates(tmp_path, monkeypatch):
    path = photo(tmp_path, 'a.jpg', '2020:09:21 00:00:00')
    def no_load(*args, **kwargs):
        raise AssertionError('pixel decode must not be used')
    monkeypatch.setattr(Image.Image, 'load', no_load)
    assert scan_photos(tmp_path)[0]['month_day'] == '09-21'
    Path(path).write_bytes(b'broken')
    assert scan_photos(tmp_path)[0]['exif_error']


def test_short_bursts_and_similar_photos_are_only_annotated(tmp_path):
    first = photo(tmp_path, 'a.jpg', '2026:05:01 10:00:00')
    second = photo(tmp_path, 'b.jpg', '2026:05:01 10:00:09')
    third = photo(tmp_path, 'c.jpg', '2026:05:01 10:01:00')
    photos = {item['name']: item for item in scan_photos(tmp_path)}
    assert photos['a.jpg']['burst_group'] == photos['b.jpg']['burst_group']
    assert photos['a.jpg']['burst_size'] == 2
    assert photos['c.jpg']['burst_group'] is None
    assert {photos[name]['similar_group'] for name in photos} == {'similar-1'}
    assert all(Path(path).exists() for path in (first, second, third))


def test_photo_review_marks_roundtrip_and_old_configs_remain_valid(tmp_path):
    path = photo(tmp_path, 'a.jpg')
    old = resolve_config(config(tmp_path, end='2026-09-21', mapping_mode='manual'), allow_empty=True)
    assert old['config']['photo_reviews'] == {}
    marked = resolve_config(config(tmp_path, end='2026-09-21', mapping_mode='manual',
                                   photo_reviews={'a.jpg': {'favorite': True, 'required': True},
                                                  'unused.jpg': {'favorite': False, 'required': False}}),
                            allow_empty=True)
    assert marked['config']['photo_reviews'] == {
        path: {'favorite': True, 'required': True}}
    assert resolve_config(marked['config'], allow_empty=True) == marked


def test_initialize_requires_library():
    with pytest.raises(ValueError, match='照片目录'):
        initialize_exif({'start_date': '2026-09-21', 'end_date': '2026-09-22'})


def test_normalized_unassigned_omits_assigned_and_excluded(tmp_path):
    path = photo(tmp_path, 'a.jpg')
    resolved = resolve_config(config(tmp_path, end='2026-09-21', mapping_mode='manual',
                                    dates={'2026-09-21': [{'path': path}]},
                                    excluded_photos=['gone.jpg'],
                                    unassigned_photos=['a.jpg', 'gone.jpg', 'pending.jpg']))
    assert resolved['config']['unassigned_photos'] == [str(tmp_path / 'pending.jpg')]
