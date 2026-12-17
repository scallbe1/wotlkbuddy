"""A vendor who walks his rounds should not win a planned trip on distance alone.

Live 20261217-104158: three merchants named by the Tirisfal profile failed target
verification inside seventy seconds, and the next candidate by pure distance was
Hamlin Atkins, 100.6 yards away with a 66-point patrol. Standing on that route
until the sweep budget expired took 15.5 of the run's 20.5 minutes, while vendors
who stand still and sell the same goods sat further away and untried.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.merchant import (PATROL_EXTRA_WALK_YARDS, prefer_static_merchants,
                                           static_merchants)

PATROLLING = dict(entry=3547, name='Hamlin Atkins', position=(2282.4, 343.5, 34.2), distance=100.6)
STILL = dict(entry=2118, name='Abigail Shiel', position=(2259.7, 275.6, 34.9), distance=300.0)


def _target(row, **over):
    return NS(**{**row, **over})


def _spawns(moving_entries):
    return NS(patrol=lambda entry, map_id, position: entry in moving_entries)


def _names(options):
    return [option.name for option in options]


def test_a_standing_vendor_is_visited_before_a_closer_patroller():
    """The run's shape: Atkins was nearest after three absentees, yet he walks."""
    log = []
    ranked = prefer_static_merchants(
        (_target(PATROLLING), _target(STILL, distance=210.0)), _spawns({3547}), 0, log.append)
    assert _names(ranked) == ['Abigail Shiel', 'Hamlin Atkins']
    assert 'who stands still, before Hamlin Atkins' in log[0]


def test_an_extremely_long_walk_leaves_the_nearest_vendor_first():
    log = []
    options = (_target(PATROLLING), _target(STILL, distance=100.6 + PATROL_EXTRA_WALK_YARDS + 50.))
    assert _names(prefer_static_merchants(options, _spawns({3547}), 0, log.append)) == _names(options)
    assert 'Nearest merchant who stands still is 551 y away' in log[0]


def test_a_list_of_only_patrollers_is_left_alone():
    log = []
    options = (_target(PATROLLING), _target(PATROLLING, name='Morley Bates', entry=3404, distance=200.0))
    assert _names(prefer_static_merchants(options, _spawns({3547, 3404}), 0, log.append)) == _names(options)
    assert log == []


def test_a_sale_beside_the_path_still_refuses_a_patroller_entirely():
    """The opportunistic filter is unchanged: no wait at all for a sale he could skip."""
    log = []
    ranked = static_merchants((_target(PATROLLING), _target(STILL)), _spawns({3547}), 0, log.append)
    assert _names(ranked) == ['Abigail Shiel']
    assert 'skipping Hamlin Atkins' in log[0]
