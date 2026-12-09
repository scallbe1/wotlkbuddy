"""Facing a moving attacker must survive transient stalls, fail closed if broken."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing.aggro_recovery import recoverable_aggro_error
from wotlkbuddy.questing.ranged_pull import face_target_in_place
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import _TURN_CALIBRATIONS


def state(facing):
    return NS(truncated=False, facing=facing,
              player=NS(guid='g', dead=False, target_guid='t'),
              combat_target=NS(dead=False))


def player_position(s):
    return NS(x=0., y=0., z=0., map_id=0, facing_rad=s.facing,
              position=NS(distance_to=lambda other: 0.))


def driver_for(facings_after_calibration):
    keyboard = Mock()
    _TURN_CALIBRATIONS[keyboard] = ('g', 0, -1, 3.0)
    return NS(keyboard=keyboard,
              emergency_stop_requested=lambda: False,
              wow_is_foreground=lambda: True), iter(facings_after_calibration)


def face(facings):
    driver, states = driver_for(facings)
    return face_target_in_place(
        state(1.0), capture=lambda: state(next(states)), driver=driver,
        player_position=player_position,
        target_position=lambda _s: NS(x=10., y=0.),
        log=lambda _m: None, sleep=lambda _d: None)


def test_single_stall_reaims_and_finishes_the_turn():
    # One pulse reads zero rotation (target strafed); the next rotates.
    assert face([0.687, 0.687, 0.2]).facing == pytest.approx(0.2)


def test_persistent_stall_still_fails_closed():
    with pytest.raises(LiveControlError,
                       match='Stationary turn did not face selected target'):
        face([1.0, 1.0, 1.0, 1.0])


def test_turn_failures_route_into_aggro_settlement():
    # The 2026-11-28 live run died because a mid-fight turn failure was not
    # recognized as a recoverable combat interruption; the verified attacker
    # still exists, so settle/reacquire must handle it.
    for message in ('Stationary turn did not face selected target',
                    'Could not face verified target within stationary turn budget',
                    'Unexpected movement during stationary turn'):
        assert recoverable_aggro_error(LiveControlError(message))
    # Identity/telemetry failures stay fatal.
    assert not recoverable_aggro_error(
        LiveControlError('Character changed while facing target'))
