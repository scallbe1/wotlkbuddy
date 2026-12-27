from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from session_cycles import stop_after
from wotlkbuddy.questing.bag_pressure import (
    BagSpaceBlocked, BagSpaceRequired, recover_hunt_bag_space, require_pull_space,
)
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from test_session_controller import session


def frame(slots, combat=False):
    return NS(truncated=False, player=NS(guid='player', dead=False, in_combat=combat),
              resources=NS(free_bag_slots=slots))


@pytest.mark.parametrize('slots', [0, 1])
def test_new_pulls_require_loot_reserve(slots):
    with pytest.raises(BagSpaceRequired):
        require_pull_space(frame(slots))
    require_pull_space(frame(slots, combat=True))
    require_pull_space(frame(2))


def test_recovery_unwinds_hunt_before_vendoring():
    ensure, report, log = Mock(), {}, Mock()
    with recover_hunt_bag_space(ensure_space=ensure, cap=lambda: frame(8),
                                report=report, log=log):
        require_pull_space(frame(0))
        pytest.fail('another pull must not happen')
    ensure.assert_called_once_with()
    assert report['bag_space_recovery'] == dict(status='recovered', before_free=0, after_free=8)


@pytest.mark.parametrize('failure', [False, True])
def test_unresolved_bag_pressure_never_resumes_questing(failure):
    ensure = Mock(side_effect=EncounterRouteUnavailable('merchant unavailable') if failure else None)
    with pytest.raises(BagSpaceBlocked):
        with recover_hunt_bag_space(ensure_space=ensure, cap=lambda: frame(0),
                                    report={}, log=Mock()):
            require_pull_space(frame(0))


def test_continuous_resumes_objectives_after_successful_vendor():
    s = session(Mock(side_effect=[
        {'bag_space_recovery': {'status': 'recovered', 'before_free': 0, 'after_free': 8}},
        {'quest_turnin': {'status': 'turned_in', 'quest_id': 376}},
    ]))
    stop_after(s, 2)
    result = s.run()
    assert result['quest_ids_turned_in'] == [376]
    assert [c.args[0].only for c in s.progress.call_args_list] == ['objectives', 'objectives']


def test_blocked_inventory_does_not_fall_through_to_quest_offers():
    s = session(Mock(side_effect=BagSpaceBlocked('merchant unavailable')))
    stop_after(s, 3)
    result = s.run()
    assert result['status'] == 'bag_space_blocked'
    s.progress.assert_called_once()


def test_real_hunt_yields_when_corpse_loot_fills_last_slot():
    from wotlkbuddy.questing.combat import _run_hunt

    before, after = frame(2), frame(0)
    objectives = NS(current=Mock(return_value=(object(), object())))
    rest = Mock()
    attack = Mock()
    services = NS(
        progress=NS(kills=0), objectives=objectives, routes=NS(),
        loot_stats=NS(), blocked=NS(), unhittable_guids=set(),
        unhittable_positions=[], telemetry=NS(
            guard=Mock(), fresh=Mock(), qlog=Mock(), rest=rest, buffs=Mock()),
        navigate=Mock(), clear_remaining_aggro=Mock(), attack=attack,
        loot=Mock(), drain_travel_corpses=Mock(return_value=after))
    with pytest.raises(BagSpaceRequired) as blocked:
        _run_hunt(services=services, profile=None, quest_id=376, pid=1,
                  capture=lambda: before, driver=Mock(), nav=Mock(), spawns=Mock(),
                  max_kills=18, sleep=Mock(), now=Mock(), log=Mock(),
                  target_xyz=Mock(), world_position=Mock(), collect_items=True,
                  reference_search_points=())
    assert blocked.value.free_slots == 0
    services.drain_travel_corpses.assert_called_once_with(before)
    rest.assert_not_called()
    attack.assert_not_called()
