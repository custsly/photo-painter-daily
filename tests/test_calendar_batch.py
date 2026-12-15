"""Small real batches cover integrity and non-destructive delivery."""
import json

from PIL import Image
import pytest

from tools.calendar_generator import batch


@pytest.fixture
def generated(tmp_path):
    photos = tmp_path / 'photos'
    photos.mkdir()
    Image.new('RGB', (80, 120), 'blue').save(photos / 'one.png')
    cfg = {'version': 1, 'start_date': '2026-12-31', 'end_date': '2027-01-01',
           'photo_dir': str(photos), 'mapping_mode': 'cycle', 'orientation': 'portrait'}
    output = tmp_path / 'batch'
    result = batch.generate(cfg, output)
    return output, cfg, result


def test_batch_roundtrip_and_deterministic_regeneration(generated, tmp_path):
    output, cfg, result = generated
    assert result['files'] == result['days'] == 2
    assert batch.verify(output)['files'] == 2
    other = tmp_path / 'second'
    progress = []
    batch.generate(cfg, other, progress=lambda done, total: progress.append((done, total)))
    assert progress == [(0, 2), (1, 2), (2, 2)]
    for file in (output / 'pic').iterdir():
        assert file.read_bytes() == (other / 'pic' / file.name).read_bytes()


def test_discard_only_sidecars_of_generated_images(tmp_path):
    pic = tmp_path / 'pic'
    pic.mkdir()
    (pic / '20260921-1.bmp').write_bytes(b'BMP')
    generated_sidecar = pic / '._20260921-1.bmp'
    generated_sidecar.write_bytes(b'metadata')
    unrelated_sidecar = pic / '._other.bmp'
    unrelated_sidecar.write_bytes(b'unrelated')
    batch.discard_generated_appledouble(pic, ['20260921-1.bmp'])
    assert not generated_sidecar.exists()
    assert (pic / '20260921-1.bmp').read_bytes() == b'BMP'
    assert unrelated_sidecar.read_bytes() == b'unrelated'


def test_existing_batch_never_overwritten(generated):
    output, cfg, _ = generated
    previous = (output / 'manifest.json').read_bytes()
    with pytest.raises(ValueError):
        batch.generate(cfg, output)
    assert (output / 'manifest.json').read_bytes() == previous


@pytest.mark.parametrize('damage', ['duplicate', 'missing_day', 'wrong_date', 'gap', 'wrong_hash', 'missing_file', 'extra_file', 'config'])
def test_batch_detects_corruption(generated, damage):
    output, _, _ = generated
    path = output / 'manifest.json'
    manifest = json.loads(path.read_text())
    if damage == 'duplicate':
        manifest['entries'].append(manifest['entries'][0].copy())
    elif damage == 'missing_day':
        manifest['entries'].pop()
    elif damage == 'wrong_date':
        manifest['entries'][0]['date'] = '2026-12-30'
    elif damage == 'gap':
        manifest['entries'][0]['index'] = 2
    elif damage == 'wrong_hash':
        manifest['entries'][0]['bmp']['sha256'] = '0' * 64
    elif damage == 'missing_file':
        (output / 'pic' / manifest['entries'][0]['filename']).unlink()
    elif damage == 'extra_file':
        (output / 'pic' / 'unlisted.txt').write_text('unexpected')
    elif damage == 'config':
        (output / 'config.resolved.json').write_text('{}')
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        batch.verify(output)


def test_sd_copy_is_verified_and_same_content_is_idempotent(generated, tmp_path):
    output, _, _ = generated
    card = tmp_path / 'card'
    card.mkdir()
    assert batch.copy_to_sd(output, card)['copied'] == 2
    assert batch.copy_to_sd(output, card)['copied'] == 0
    for file in (output / 'pic').iterdir():
        assert file.read_bytes() == (card / 'pic' / file.name).read_bytes()


def test_sd_conflict_rejected_before_any_copy(generated, tmp_path):
    output, _, _ = generated
    card = tmp_path / 'card'
    target = card / 'pic'
    target.mkdir(parents=True)
    collision = target / '20270101-1.bmp'
    collision.write_bytes(b'keep existing user data')
    with pytest.raises(ValueError):
        batch.copy_to_sd(output, card)
    assert collision.read_bytes() == b'keep existing user data'
    assert list(target.iterdir()) == [collision]


def test_invalid_input_does_not_leave_published_batch(tmp_path):
    photos = tmp_path / 'photos'
    photos.mkdir()
    (photos / 'bad.png').write_bytes(b'broken')
    cfg = {'start_date': '2026-01-01', 'end_date': '2026-01-01', 'photo_dir': str(photos)}
    output = tmp_path / 'batch'
    with pytest.raises(ValueError):
        batch.generate(cfg, output)
    assert not output.exists()


def test_sd_rejects_stale_same_day_number_but_preserves_other_days(generated, tmp_path):
    output, _, _ = generated
    target = tmp_path / 'card' / 'pic'
    target.mkdir(parents=True)
    stale = target / '20261231-2.bmp'
    stale.write_bytes((output / 'pic' / '20261231-1.bmp').read_bytes())
    with pytest.raises(ValueError, match='多余'):
        batch.copy_to_sd(output, target.parent)
    assert list(target.iterdir()) == [stale]
    other_day = target / '20251231-2.bmp'
    stale.rename(other_day)
    before = other_day.read_bytes()
    assert batch.copy_to_sd(output, target.parent)['copied'] == 2
    assert other_day.read_bytes() == before


def test_failed_copy_removes_only_its_partial_file(generated, tmp_path, monkeypatch):
    output, _, _ = generated
    card = tmp_path / 'card'
    card.mkdir()

    def fail(incoming, stream):
        stream.write(b'partial')
        raise OSError('simulated write failure')

    monkeypatch.setattr(batch.shutil, 'copyfileobj', fail)
    with pytest.raises(OSError, match='simulated'):
        batch.copy_to_sd(output, card)
    assert list((card / 'pic').iterdir()) == []
