from copy import deepcopy

import pytest

from tools.calendar_generator.uniform_batch import build_uniform_schedule


def config(dates):
    return {'photo_dir': '/external/photos',
            'dates': {day: [{'path': path} for path in paths] for day, paths in dates.items()}}


def test_uniform_schedule_keeps_first_photo_and_every_source_photo():
    original = config({'2027-01-01': ['a', 'b', 'c', 'd'],
                       '2027-01-02': ['e'],
                       '2027-01-03': ['f'],
                       '2027-01-04': ['g', 'h']})
    snapshot = deepcopy(original)
    result, plan = build_uniform_schedule(original)
    assert original == snapshot
    assert [entry['path'] for entry in result['dates']['2027-01-01']] == ['a', 'b']
    assert [entry['path'] for entry in result['dates']['2027-01-02']] == ['e', 'c']
    assert [entry['path'] for entry in result['dates']['2027-01-03']] == ['f', 'd']
    assert result['dates']['2027-01-04'] == snapshot['dates']['2027-01-04']
    assert plan['days_with_one_photo'] == 0
    assert plan['days_with_two_photos'] == 4
    assert plan['redistributed_photo_count'] == 2


def test_explicit_first_photo_swap_preserves_user_replacement():
    original = config({'2027-09-18': ['a'], '2027-09-19': ['b'], '2027-09-21': ['c']})
    result, plan = build_uniform_schedule(original, [('2027-09-18', '2027-09-21')])
    assert result['dates']['2027-09-18'] == [{'path': 'c'}]
    assert result['dates']['2027-09-21'] == [{'path': 'a'}]
    assert plan['first_photo_swaps'] == [{'first': '2027-09-18', 'second': '2027-09-21'}]


def test_excess_photos_cannot_fit_without_dropping_one():
    with pytest.raises(ValueError, match='超过单张日期容量'):
        build_uniform_schedule(config({'2027-01-01': ['a', 'b', 'c']}))


def test_empty_day_and_duplicate_source_are_rejected():
    with pytest.raises(ValueError, match='至少有一张'):
        build_uniform_schedule(config({'2027-01-01': ['a'], '2027-01-02': []}))
    with pytest.raises(ValueError, match='重复路径'):
        build_uniform_schedule(config({'2027-01-01': ['a'], '2027-01-02': ['a']}))
