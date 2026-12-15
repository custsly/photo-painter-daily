"""Explicit sparse exports must never be mistaken for a complete year."""
import json

import pytest
from PIL import Image

from tools.calendar_generator.batch import generate, verify, copy_to_sd


@pytest.fixture
def sparse(tmp_path):
    source = tmp_path / 'photo.png'
    Image.new('RGB', (480, 800), 'red').save(source)
    config = {'version': 1, 'start_date': '2026-09-21', 'end_date': '2026-09-23',
              'mapping_mode': 'manual', 'export_policy': 'assigned_only',
              'dates': {'2026-09-22': [{'path': str(source)}, {'path': str(source)}]}}
    output = tmp_path / 'batch'
    result = generate(config, output)
    return output, result


def test_sparse_batch_records_gaps_and_contiguous_daily_numbers(sparse):
    output, result = sparse
    assert result['files'] == 2 and result['days'] == 1
    assert result['skipped_dates'] == ['2026-09-21', '2026-09-23']
    assert verify(output)['skipped_dates'] == result['skipped_dates']
    assert {p.name for p in (output/'pic').iterdir()} == {'20260922-1.bmp', '20260922-2.bmp'}


def test_tampered_sparse_gap_record_fails(sparse):
    output, _ = sparse
    file = output / 'manifest.json'
    manifest = json.loads(file.read_text())
    manifest['skipped_dates'] = []
    file.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='空日期'):
        verify(output)


def test_old_card_photo_on_intentionally_empty_day_is_not_silently_kept(sparse, tmp_path):
    output, _ = sparse
    target = tmp_path / 'card' / 'pic'
    target.mkdir(parents=True)
    stale = target / '20260921-1.bmp'
    stale.write_bytes((output/'pic'/'20260922-1.bmp').read_bytes())
    with pytest.raises(ValueError, match='多余'):
        copy_to_sd(output, target.parent)
    assert list(target.iterdir()) == [stale]
