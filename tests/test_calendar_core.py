"""Calendar coverage, composition, and the firmware's exact BMP contract."""
from datetime import date, timedelta
import struct

from PIL import Image, ImageCms
import pytest

from tools.calendar_generator import core


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / 'photo.png'
    Image.new('RGB', (80, 120), (103, 145, 197)).save(path)
    return path


def config_for(photo, start='2026-12-31', end=None):
    return {'version': 1, 'start_date': start, 'end_date': end or start,
            'orientation': 'portrait', 'mapping_mode': 'cycle',
            'photo_dir': str(photo.parent)}


@pytest.mark.parametrize(('start', 'end', 'count'), [
    ('2025-01-01', '2025-12-31', 365),
    ('2024-01-01', '2024-12-31', 366),
    ('2025-07-01', '2026-07-01', 366),
])
def test_complete_date_ranges_without_rendering(photo, start, end, count):
    entries = core.resolve_config(config_for(photo, start, end))['entries']
    assert len(entries) == count
    assert [row['date'] for row in entries] == [
        (date.fromisoformat(start) + timedelta(days=i)).isoformat() for i in range(count)]
    assert len({row['filename'] for row in entries}) == count
    for row in entries:
        assert row['filename'] == date.fromisoformat(row['date']).strftime('%Y%m%d-1.bmp')


def test_cross_year_weekdays_drawn_from_entry_date(photo, monkeypatch):
    labels = []
    monkeypatch.setattr(core, '_draw_fitted_label', lambda canvas, text, *args, **kwargs: labels.append(text))
    resolved = core.resolve_config(config_for(photo, '2026-12-31', '2027-01-01'))
    for entry in resolved['entries']:
        core.render_entry(entry)
    assert labels == ['31', '2026年12月', '星期四', '01', '2027年1月', '星期五']


def _color_bbox(image, color):
    mask = Image.new('1', image.size)
    mask.putdata([pixel == color for pixel in image.getdata()])
    return mask.getbbox()


def _center(bounds):
    return ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2)


def test_portrait_calendar_labels_are_centered_with_and_without_event():
    plain = core._calendar_band({'date': '2026-09-21'}, 'portrait', core.DEFAULT_FONT)
    assert _center(_color_bbox(plain, core.COLORS['black'])) == pytest.approx((240, 80), abs=2)

    event = core._calendar_band({'date': '2026-09-21',
                                 'event': {'text': '秋天的第一场雨', 'color': 'red'}},
                                'portrait', core.DEFAULT_FONT)
    assert _center(_color_bbox(event, core.COLORS['black']))[0] == pytest.approx(240, abs=2)
    assert _center(_color_bbox(event, core.COLORS['red']))[0] == pytest.approx(240, abs=2)


def test_daily_indexes_are_numeric_and_not_lexical(photo):
    cfg = config_for(photo)
    cfg['dates'] = {'2026-12-31': [{'path': str(photo)} for _ in range(12)]}
    entries = core.resolve_config(cfg)['entries']
    assert [row['index'] for row in entries] == list(range(1, 13))
    assert entries[9]['filename'] == '20261231-10.bmp'


def test_strict_mapping_does_not_silently_repeat(photo):
    cfg = config_for(photo, '2026-12-31', '2027-01-01')
    cfg['mapping_mode'] = 'strict'
    with pytest.raises(ValueError):
        core.resolve_config(cfg)
    cfg['mapping_mode'] = 'cycle'
    resolved = core.resolve_config(cfg)
    assert len(resolved['entries']) == 2
    assert any('cycle' in warning for warning in resolved['warnings'])


def test_hold_mapping_requires_enough_photos(photo):
    cfg = config_for(photo, '2026-12-30', '2027-01-01')
    cfg.update(mapping_mode='hold', hold_days=2)
    with pytest.raises(ValueError):
        core.resolve_config(cfg)
    cfg['end_date'] = '2026-12-31'
    assert len(core.resolve_config(cfg)['entries']) == 2


@pytest.mark.parametrize('change', [
    {'start_date': '2026-02-29'}, {'end_date': '2025-12-30'},
    {'photos_per_day': True}, {'photos_per_day': 0}, {'orientation': 'diagonal'},
    {'dates': {'2026-12-31': []}},
    {'dates': {'2027-01-01': [{'path': 'missing.png'}]}},
])
def test_invalid_config_rejected(photo, change):
    cfg = config_for(photo)
    cfg.update(change)
    with pytest.raises(ValueError):
        core.resolve_config(cfg)


def test_missing_photo_rejected(photo):
    cfg = config_for(photo)
    cfg['dates'] = {'2026-12-31': [{'path': str(photo.parent / 'missing.png')}]}
    with pytest.raises(ValueError):
        core.resolve_config(cfg)


@pytest.mark.parametrize(('orientation', 'size'), [('portrait', (480, 800)), ('landscape', (800, 480))])
def test_render_is_exact_six_color_rgb_with_crisp_text(photo, tmp_path, orientation, size):
    entry = core.resolve_config(config_for(photo))['entries'][0]
    image = core.render_entry(entry, orientation)
    assert image.mode == 'RGB' and image.size == size
    assert set(image.getdata()) <= set(core.PALETTE)
    band_height = 160 if orientation == 'portrait' else 120
    assert set(image.crop((0, size[1] - band_height, size[0], size[1])).getdata()) == {(0, 0, 0), (255, 255, 255)}
    target = tmp_path / 'out.bmp'
    image.save(target)
    info = core.validate_bmp(target)
    assert (info['width'], info['height'], info['bits'], info['size']) == (*size, 24, 1152054)


def test_exif_orientation_is_applied(tmp_path):
    path = tmp_path / 'rotated.jpg'
    image = Image.new('RGB', (60, 20), 'red')
    image.paste('blue', (30, 0, 60, 20))
    exif = Image.Exif()
    exif[274] = 6
    image.save(path, exif=exif, quality=100, subsampling=0)
    normalized = core._load_photo(path)
    assert normalized.size == (20, 60)
    assert normalized.getpixel((10, 5))[0] > 240
    assert normalized.getpixel((10, 55))[2] > 240


@pytest.mark.parametrize(('make', 'model', 'preview_sizes', 'orientation', 'expected_size'), [
    ('NIKON CORPORATION', 'NIKON Z 5', [(32, 20), (81, 54)], 1, (120, 80)),
    ('Canon', 'Canon EOS RP', [(81, 54)], 8, (80, 120)),
    ('DJI', 'PP-101', [(40, 22)], 1, (120, 80)),
])
def test_camera_mpo_selects_full_resolution_frame_zero(tmp_path, make, model, preview_sizes,
                                                        orientation, expected_size):
    path = tmp_path / f'{model}.JPG'
    primary = Image.new('RGB', (120, 80), 'red')
    exif = Image.Exif()
    exif[274] = orientation
    exif[271] = make
    exif[272] = model
    exif[36867] = '2026:09:23 12:34:56'
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    previews = [Image.new('RGB', size, 'blue') for size in preview_sizes]
    primary.save(path, format='MPO', save_all=True, append_images=previews,
                 exif=exif, icc_profile=profile, quality=100, subsampling=0)

    with Image.open(path) as source:
        assert source.format == 'MPO'
        assert source.n_frames == len(previews) + 1

    normalized = core._load_photo(path)
    scanned = core.scan_photos(tmp_path)[0]

    assert normalized.size == expected_size
    assert normalized.getpixel((normalized.width // 2, normalized.height // 2))[0] > 240
    assert (scanned['width'], scanned['height']) == expected_size
    assert scanned['captured_at'] == '2026-09-23T12:34:56'


def test_ordinary_jpeg_remains_single_frame(tmp_path):
    path = tmp_path / 'ordinary.jpg'
    Image.new('RGB', (40, 30), 'blue').save(path, quality=100, subsampling=0)
    assert core._load_photo(path).size == (40, 30)


def test_animated_png_remains_unsupported(tmp_path):
    path = tmp_path / 'animated.png'
    Image.new('RGB', (4, 4), 'red').save(
        path, save_all=True, append_images=[Image.new('RGB', (4, 4), 'blue')],
        duration=100, loop=0,
    )
    with pytest.raises(ValueError, match='不支持多帧或动画图片'):
        core._load_photo(path)


def test_transparency_composited_on_white(tmp_path):
    path = tmp_path / 'transparent.png'
    Image.new('RGBA', (4, 4), (255, 0, 0, 0)).save(path)
    image = core._load_photo(path)
    assert image.mode == 'RGB'
    assert set(image.getdata()) == {(255, 255, 255)}


@pytest.mark.parametrize('size', [(120, 30), (30, 120), (80, 80)])
@pytest.mark.parametrize('fit', ['auto', 'cover', 'contain'])
def test_photo_ratios_fit_without_changing_output_contract(tmp_path, size, fit):
    path = tmp_path / 'ratio.png'
    Image.new('RGB', size, 'red').save(path)
    cfg = config_for(path)
    cfg['dates'] = {'2026-12-31': [{'path': str(path), 'fit': fit}]}
    entry = core.resolve_config(cfg)['entries'][0]
    image = core.render_entry(entry)
    assert image.size == (480, 800)
    assert image.getpixel((240, 320)) == (255, 0, 0)
    if fit == 'cover' or fit == 'auto' and size == (80, 80):
        assert image.getpixel((0, 0)) == (255, 0, 0)
    else:
        assert image.getpixel((0, 0)) == (255, 255, 255)


def test_auto_fit_preserves_zoom_contract(photo):
    cfg = config_for(photo)
    cfg['fit'] = 'auto'
    cfg['dates'] = {'2026-12-31': [{'path': str(photo), 'fit': 'auto', 'zoom': 1.1}]}
    with pytest.raises(ValueError, match='智能适配'):
        core.resolve_config(cfg)


@pytest.mark.parametrize('kind', ['corrupt', 'multiframe', 'missing_glyph'])
def test_preflight_rejects_unusable_inputs(photo, kind):
    cfg = config_for(photo)
    if kind == 'corrupt':
        photo.write_bytes(b'not a picture')
    elif kind == 'multiframe':
        Image.new('RGB', (4, 4), 'red').save(photo, save_all=True,
            append_images=[Image.new('RGB', (4, 4), 'blue')], duration=100, loop=0)
    else:
        cfg['events'] = {'2026-12-31': {'text': '\U0010ffff', 'color': 'red'}}
    with pytest.raises(ValueError):
        core.preflight(core.resolve_config(cfg))


@pytest.mark.parametrize('damage', ['magic', 'bits', 'compressed', 'topdown', 'offset', 'truncated', 'color'])
def test_validate_bmp_rejects_bad_transport(tmp_path, damage):
    path = tmp_path / 'image.bmp'
    Image.new('RGB', (480, 800), 'white').save(path)
    data = bytearray(path.read_bytes())
    if damage == 'magic':
        data[:2] = b'XX'
    elif damage == 'bits':
        struct.pack_into('<H', data, 28, 32)
    elif damage == 'compressed':
        struct.pack_into('<I', data, 30, 1)
    elif damage == 'topdown':
        struct.pack_into('<i', data, 22, -800)
    elif damage == 'offset':
        struct.pack_into('<I', data, 10, 55)
    elif damage == 'truncated':
        data = data[:-3]
    elif damage == 'color':
        data[54:57] = bytes((127, 127, 127))
    path.write_bytes(data)
    with pytest.raises(ValueError):
        core.validate_bmp(path)
