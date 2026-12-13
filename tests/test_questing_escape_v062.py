"""Escaping a blocked quest cycle: partial camp routes, wider deferral,
catch-up offers while the hunt is blocked, and a durable recovery memo."""
from argparse import Namespace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_navigation import camp_transit_legs
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.quest_priority import defer_blocked_quest
from wotlkbuddy.questing.session_controller import QuestSession
from wotlkbuddy.live.control import LiveControlError

PARTIAL = 'Navmesh route does not reach the quest destination (partial path)'


def point(x, y, z=50.0):
    return Vec3(x, y, z)


def test_partial_camp_prefix_is_walked_then_replanned():
    dest = point(3080.0, -560.0, 127.0)
    start = point(2900.0, 40.0, 55.0)
    endpoint = point(3000.0, -300.0, 90.0)
    path = (start, endpoint)
    seen = []

    def validate(_path, _start, target, *, max_step, max_distance=None):
        seen.append(target)
        if _path[-1].distance_to(target) > 6:
            raise LiveControlError(PARTIAL)
        return tuple(_path)

    logs = []
    legs, gap = camp_transit_legs(path, start, dest, None, validate, logs.append,
                                  max_step=18.0)
    assert legs and gap is not None and gap > 6 and seen == [dest, endpoint]
    assert any('Partial mesh route' in line for line in logs)


def test_second_partial_without_meaningful_gain_is_a_typed_defer():
    dest = point(3080.0, -560.0)
    start = point(3020.0, -420.0)
    endpoint = point(3050.0, -480.0)          # ~86 y short; gap barely moved
    path = (start, endpoint)

    def validate(_path, _start, target, *, max_step, max_distance=None):
        raise LiveControlError(PARTIAL)

    with pytest.raises(EncounterRouteUnavailable):
        camp_transit_legs(path, start, dest, 90.0, validate, lambda _m: None)


def test_partial_that_never_closes_on_the_camp_defers_immediately():
    dest = point(3080.0, -560.0)
    start = point(3000.0, -300.0)
    endpoint = point(2990.0, -290.0)          # drifting away
    path = (start, endpoint)

    def validate(_path, _start, target, *, max_step, max_distance=None):
        raise LiveControlError(PARTIAL)

    with pytest.raises(EncounterRouteUnavailable):
        camp_transit_legs(path, start, dest, None, validate, lambda _m: None)


def test_unrelated_route_error_is_never_treated_as_a_partial_prefix():
    dest = point(3080.0, -560.0)
    start = point(2900.0, 40.0)

    def validate(_path, _start, _target, *, max_step, max_distance=None):
        raise LiveControlError('Navmesh path needs an unsupported vertical/off-mesh transition')

    with pytest.raises(LiveControlError) as caught:
        camp_transit_legs((start, dest), start, dest, None, validate,
                          lambda _m: None)
    assert 'vertical' in str(caught.value)


def _journal_state():
    objective = NS(done=False, description='Calvin Montague slain: 0/1')
    return NS(player=NS(guid='player-aarr', level=13),
              quests=[NS(quest_id=372, complete=False, objectives=(objective,))])


def test_recoverable_hunt_failure_defers_the_objective():
    memory = {}
    with pytest.raises(LiveControlError) as caught:
        with defer_blocked_quest(_journal_state(), 372, memory,
                                 now=lambda: 100.0):
            raise LiveControlError(PARTIAL)
    assert caught.value.args[0] == PARTIAL
    deferred_at, level, _progress = memory[('player-aarr', 372)][:3]
    assert deferred_at == 220.0 and level == 13


def test_unrecoverable_hunt_failure_still_propagates_without_defer():
    memory = {}
    with pytest.raises(LiveControlError):
        with defer_blocked_quest(_journal_state(), 372, memory,
                                 now=lambda: 100.0):
            raise LiveControlError('Active WoW PID changed')
    assert memory == {}


def _controller(monkeypatch, guarded_results):
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.capture_monitor',
                        lambda _m: NS(truncated=False,
                                      player=NS(guid='player-aarr', dead=False)))
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.WindowsKeyboard',
                        lambda: NS(emergency_stop_requested=lambda: False,
                                   wow_is_foreground=lambda: True))
    session = QuestSession(
        Namespace(auto_minutes=180, monitor=0, max_cycles=4),
        Mock(), Mock(), 0.0)
    calls = []

    def fake_guarded(mode, cycle):
        calls.append(mode)
        return next(guarded_results)

    monkeypatch.setattr(session, 'guarded_phase', fake_guarded)
    monkeypatch.setattr(session, 'time_expired', lambda: False)
    return session, calls


def test_blocked_hunt_cycle_still_runs_the_catchup_offer_phase(monkeypatch):
    accepted = {'accepted_quests': {'Calvin Montague': [590]}}
    results = iter([None, accepted, {}, {}, None, {}])
    session, calls = _controller(monkeypatch, results)
    session.run()
    # Cycle 1: hunt declined -> catch-up accepted quest 590; cycle 2: hunt
    # reports without progress -> offers run as before; cycle 3: hunt
    # declined and nothing new was accepted -> the run stops honestly.
    assert calls[:2] == ['objectives', 'quests']
    assert session.accepted_ids == [590]
    assert session.reason == 'no_supported_objectives_or_reachable_quest_offers'


def test_recovery_offer_memo_survives_across_phases():
    session = QuestSession(Namespace(auto_minutes=180, monitor=0),
                           Mock(), Mock(), 0.0)
    session.phase('quests')
    child = session.progress.call_args.args[0]
    assert child._recovery_offer_memory is session.recovery_offer_memory
    child._recovery_offer_memory[('giver', 590)] = 1234.5
    session.phase('quests')
    again = session.progress.call_args.args[0]
    assert again._recovery_offer_memory[('giver', 590)] == 1234.5
