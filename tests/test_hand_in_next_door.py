"""Live 20261224-214306: he left town with a finished quest, its receiver 65 yards away, twice.

Then the game dropped the connection, and for 55 minutes the log said 'wait'.
"""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest
from test_quest_batching import fixture
from test_session_controller import session

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import hearth_travel, session_controller
from wotlkbuddy.questing.hunt_telemetry import HandInHere
from wotlkbuddy.questing.quest_batching import (choose_ready_turnin, local_batch_plan, ready_receivers,
                                                receiver_position)
from wotlkbuddy.questing.quest_strikes import counts


def above_his_level():
    """A hand-in (13) above his level (11), and lower work (9) not yet begun."""
    profile, state, current, args = fixture()
    family = replace(state.quests[0], level=9)
    return profile, replace(state, quests=(family, replace(state.quests[1], level=13))), current, args


def test_a_finished_quest_is_handed_in_next_door_whatever_its_level():
    profile, state, current, args = above_his_level()
    receiver = receiver_position(profile, 361)
    logs = []
    current.position = Vec3(receiver.x + 65., receiver.y, receiver.z)
    assert choose_ready_turnin(args, profile, state, current, log=logs.append).quest_id == 361
    assert any('next door, 65y away' in line for line in logs)
    assert local_batch_plan(args, profile, state, current) is None
    # From the next village the lower quest's work still comes first.
    current.position = Vec3(receiver.x + 400., receiver.y, receiver.z)
    assert choose_ready_turnin(args, profile, state, current, log=logs.append) is None


@pytest.mark.parametrize('landed, stops', [(65., True), (400., True), (1500., False)])
def test_a_ride_that_lands_him_next_door_stops_there(monkeypatch, landed, stops):
    """The bat set him down in Tarren Mill and he walked straight out again."""
    profile, state, current, args = above_his_level()
    receiver = receiver_position(profile, 361)
    driver = NS(ready_receivers=ready_receivers(args, profile, state))
    assert set(driver.ready_receivers) == {361}
    there = NS(map_id=0, position=Vec3(receiver.x + landed, receiver.y, receiver.z))
    monkeypatch.setattr(hearth_travel, 'quickest_way', lambda *a, **k: (state, there))
    away = NS(map_id=0, position=Vec3(receiver.x + 5000., receiver.y, receiver.z))
    ride = lambda origin: hearth_travel.consider_hearth(state, origin, Vec3(0., 0., 0.), driver=driver,
                                                        log=lambda m: None)
    if stops:
        with pytest.raises(HandInHere) as stopped:
            ride(away)
        assert not counts(stopped.value)        # no strike against the quest he was on his way to
    else:
        assert ride(away) == (state, there)
    assert ride(there) == (state, there)        # no ride, no stop


def test_out_of_the_game_he_waits_in_one_cycle_and_says_so(monkeypatch):
    s = session()
    s.identity = {'guid': 'me'}
    clock, back = [1000.], NS(player=NS(guid='me'))

    def observe(**kw):
        clock[0] += 28.
        return back if clock[0] > 1000. + 55 * 60 else None
    said = []
    monkeypatch.setattr(session_controller, 'observe_owner', observe)
    monkeypatch.setattr(session_controller, 'log_console', said.append)
    monkeypatch.setattr(session_controller.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(type(s), 'time_expired', lambda self: False)
    assert s.wait_for_character(None) is back
    assert 'disconnected, logged out' in said[0] and 'Back in the game after 55 min' in said[-1]
    assert 8 <= len(said) <= 13 and not s.steps


def test_what_waits_here_goes_before_a_hand_in_far_away(monkeypatch):
    """Live 20261229-001606: Piznik five yards away with an escort, and he left for a hand-in 6779 yards off."""
    from wotlkbuddy.questing import escort_session
    profile, state, current, args = above_his_level()
    state = replace(state, quests=(state.quests[1],))
    receiver = receiver_position(profile, 361)
    current.position = Vec3(receiver.x + 4000., receiver.y, receiver.z)
    here = NS(title="Gerenzo's Orders", npc_name='Piznik', route=(Vec3(receiver.x + 4005., receiver.y, receiver.z),))
    monkeypatch.setattr(escort_session, 'waiting_escort', lambda *a, **k: here)
    logs = []
    assert choose_ready_turnin(args, profile, state, current, log=logs.append) is None
    assert "'A Letter Undelivered' is 4000y away" in logs[-1]
    here.route = (Vec3(receiver.x + 8000., receiver.y, receiver.z),)
    assert choose_ready_turnin(args, profile, state, current, log=logs.append).quest_id == 361


@pytest.mark.parametrize('work, stays', [(50., True), (2000., False)])
def test_the_work_beside_him_goes_before_a_lower_hand_in_far_away(monkeypatch, work, stays):
    from wotlkbuddy.questing import quest_batching as qb
    monkeypatch.setattr(qb, 'receiver_distance', lambda *a: 1874.)
    monkeypatch.setattr(qb, 'objective_distance', lambda *a: work)
    assert qb.beside_him(None, NS(profile_step=1), NS(quest_id=1), NS(position=None), None) is stays
