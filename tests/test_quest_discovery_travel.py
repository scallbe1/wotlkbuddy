from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.missed_quests import RecoveryOffer, recovery_offers
from wotlkbuddy.questing.npc_catalog import NpcDestination
from wotlkbuddy.questing.quest_travel import (
    choose_recovery_route, visit_remote_quest_giver, plan_recovery_offer,
)
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.live.control import LiveControlError


def offer(x, entry=1):
    return RecoveryOffer(NpcDestination('Giver', entry, Vec3(x, 0, 0), x, 'test', 'quest'),
                         frozenset({entry}), 5)


def environment():
    state = NS(truncated=False, player=NS(guid='p', dead=False, in_combat=False, level=12), quests=())
    world = NS(map_id=0, position=Vec3(0, 0, 0))
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    return state, world, driver


def test_selects_by_route_cost_and_skips_unreachable_giver():
    _, world, _ = environment()
    def path(map_id, origin, destination):
        if destination.x == 10:
            return [origin, Vec3(0, 100, 0), destination]
        if destination.x == 30:
            return [origin, Vec3(5, 0, 0)]  # partial
        return [origin, destination]
    chosen = choose_recovery_route((offer(10), offer(20, 2), offer(30, 3)),
        nav=NS(find_path=path), world=world, guard=lambda: None, now=lambda: 0)
    assert chosen.giver.entry == 2


def test_guards_are_not_swallowed_and_hazards_reject_route():
    state, world, driver = environment()
    nav = NS(find_path=lambda m, a, b: [a, b])
    assert choose_recovery_route((offer(100),), nav=nav, world=world,
        guard=lambda: None, hazards=(Vec3(50, 0, 0),), now=lambda: 0) is None
    driver.wow_is_foreground = lambda: False
    with pytest.raises(LiveControlError, match='Unsafe state'):
        plan_recovery_offer((offer(100),), nav=nav, world=world, state=state,
                            location=lambda: (state, world), driver=driver)


def test_remote_giver_uses_guarded_waypoints_then_one_final_target_visit():
    state, world, driver = environment()
    visits = []
    def visit(**kw):
        visits.append(kw)
        world.position = kw.get('_waypoint', kw.get('destination_hint'))
        return state
    result = visit_remote_quest_giver(offer(1400).giver, location=lambda: (state, world),
        driver=driver, nav=NS(find_path=lambda m, a, b: [a, b]), visit=visit, now=lambda: 0)
    assert result is state and world.position == Vec3(1400, 0, 0)
    assert len(visits) > 1 and all('_waypoint' in v for v in visits[:-1])
    assert 'destination_hint' in visits[-1] and '_waypoint' not in visits[-1]
    points = [Vec3(0, 0, 0)] + [v['_waypoint'] for v in visits[:-1]]
    assert all(a.distance_to(b) <= 450 for a, b in zip(points, points[1:]))


def test_no_interaction_after_partial_route_map_change_or_unconfirmed_leg():
    for failure in ('partial', 'map', 'arrival'):
        state, world, driver = environment()
        visits = []
        def visit(**kw):
            visits.append(kw)
            if failure == 'map':
                world.map_id = 1
        nav = NS(find_path=lambda m, a, b: [a, Vec3(5, 0, 0)] if failure == 'partial' else [a, b])
        with pytest.raises(LiveControlError):
            visit_remote_quest_giver(offer(1400).giver, location=lambda: (state, world),
                driver=driver, nav=nav, visit=visit, now=lambda: 0)
        assert all('destination_hint' not in v for v in visits)


def test_planning_time_counts_against_travel_budget():
    state, world, driver = environment()
    clock = [0]
    def path(m, a, b):
        clock[0] = 440
        return [a, b]
    visit = Mock()
    with pytest.raises(EncounterRouteUnavailable, match='planning exhausted'):
        visit_remote_quest_giver(offer(1400).giver, location=lambda: (state, world),
            driver=driver, nav=NS(find_path=path), visit=visit, now=lambda: clock[0])
    visit.assert_not_called()


def test_candidates_beyond_old_radius_are_available_with_explicit_travel_budget():
    from test_missed_tirisfal_quests import fixture, ids
    profile, state, current, db = fixture()
    assert 705 not in ids(recovery_offers(profile, state, current, db, {}, now=1000, metadata={}))
    assert 705 in ids(recovery_offers(profile, state, current, db, {}, now=1000,
                                     metadata={}, radius=4000))


def test_offer_acceptance_waits_for_remote_visit(monkeypatch):
    from wotlkbuddy.questing import local_offers, missed_quests
    state, world, driver = environment()
    state.merchant_open, state.dialog = False, None
    chosen = offer(900)
    monkeypatch.setattr(local_offers, 'nearby_profile_quest_givers', lambda **k: ())
    monkeypatch.setattr(missed_quests, 'recovery_offers', lambda *a, **k: (chosen,))
    steps = []
    def visit(**kw):
        steps.append('walk' if '_waypoint' in kw else 'target')
        world.position = kw.get('_waypoint', kw.get('destination_hint'))
        return state
    monkeypatch.setattr(local_offers, 'visit_npc', visit)
    def accept(**kw):
        assert steps[-1] == 'target'
        assert kw['allowed_quest_ids'] == chosen.quest_ids
        return (1,)
    monkeypatch.setattr(local_offers, 'accept_npc_offers', accept)
    result = local_offers.collect_profile_offers(profile=None, location=lambda: (state, world),
        cap=lambda: state, driver=driver, nav=NS(find_path=lambda m, a, b: [a, b]), db=None,
        pid=1, hud=Mock(), set_native_status=Mock(), log=Mock(), memory={}, now=lambda: 0)
    assert result == {'Giver': (1,)} and steps[0] == 'walk' and steps[-1] == 'target'


def test_rejected_candidates_explain_themselves():
    _, world, _ = environment()
    def path(map_id, origin, destination):
        if destination.x == 40:
            raise ValueError('no mesh')
        return [origin, Vec3(20, 0, 0), destination]
    messages = []
    chosen = choose_recovery_route((offer(40, 4), offer(60, 6)), nav=NS(find_path=path),
        world=world, guard=lambda: None, hazards=(Vec3(20, 0, 0),), now=lambda: 0,
        log=messages.append)
    assert chosen is None
    assert any('no route to Giver (entry 4)' in m for m in messages)
    assert any('crosses an observed unsafe pack' in m for m in messages)


def test_guard_move_abort_is_logged_then_reraised():
    state, world, driver = environment()
    moved = NS(map_id=0, position=Vec3(100, 0, 0))
    messages = []
    with pytest.raises(EncounterRouteUnavailable, match='Player moved'):
        plan_recovery_offer((offer(100),), nav=NS(find_path=lambda m, a, b: [a, b]),
            world=world, state=state, location=lambda: (state, moved),
            driver=driver, log=messages.append)
    assert any('route comparison aborted' in m for m in messages)



def test_local_catchup_beats_lower_level_remote_offer():
    from dataclasses import replace
    _, world, _ = environment()
    nearby = replace(offer(75, 2), level_rank=12)
    distant = replace(offer(2500, 3), level_rank=4)
    result = choose_recovery_route((distant, nearby),
        nav=NS(find_path=lambda m, a, b: [a, b]), world=world,
        guard=lambda: None, now=lambda: 0)
    assert result == nearby


def test_a_remote_giver_is_flown_to_when_that_is_quicker(monkeypatch):
    """Live 20261228-144543: eleven minutes on foot from the Crossroads to Stonetalon, the flight known."""
    from wotlkbuddy.questing import hearth_travel
    state, world, driver = environment()
    asked = []

    def fly(first, where, destination, **kw):
        asked.append(destination)
        world.position = Vec3(1200, 0, 0)
    monkeypatch.setattr(hearth_travel, 'fastest_start', fly)
    visits = []
    visit_remote_quest_giver(offer(3000).giver, location=lambda: (state, world), driver=driver,
        nav=NS(find_path=lambda m, a, b: [a, b]), now=lambda: 0, pid=1, capture=lambda: state, spawns=None, log=print,
        visit=lambda **kw: (visits.append(kw), setattr(world, 'position', kw.get('_waypoint', kw.get('destination_hint')))))
    assert asked == [Vec3(3000, 0, 0)] and len(visits) < 7
    asked.clear()
    visit_remote_quest_giver(offer(3400).giver, location=lambda: (state, world), driver=driver,
        nav=NS(find_path=lambda m, a, b: [a, b]), now=lambda: 0, pid=1, capture=lambda: state, spawns=None, log=print,
        visit=lambda **kw: setattr(world, 'position', kw.get('_waypoint', kw.get('destination_hint'))))
    assert not asked                    # 400 yards are walked


def test_the_end_of_a_leg_on_a_slope_counts_whatever_height_the_mesh_gives_it():
    """Live 20261228: three walks to Piznik ended at the same slope, 5.3 yards lower than the mesh had it."""
    state, world, driver = environment()
    def visit(**kw):
        p = kw.get('_waypoint', kw.get('destination_hint'))
        world.position = Vec3(p.x, p.y, p.z-9.) if '_waypoint' in kw else p
        return state
    assert visit_remote_quest_giver(offer(1400).giver, location=lambda: (state, world), driver=driver,
        nav=NS(find_path=lambda m, a, b: [a, b]), visit=visit, now=lambda: 0) is state


def test_the_last_givers_window_is_closed_before_a_flight_is_looked_for(monkeypatch):
    """Live 20270101-182339: Nara Wildmane's window was still open, so no flight from Thunder Bluff was considered."""
    from wotlkbuddy.questing import dialog_cleanup, hearth_travel, quest_travel
    open_, closed, seen = NS(dialog=NS(kind='detail'), player=NS(guid='p')), NS(dialog=NS(kind='none')), []
    monkeypatch.setattr(dialog_cleanup, 'dismiss_quest_dialog', lambda **k: closed)
    monkeypatch.setattr(hearth_travel, 'fastest_start', lambda state, *a, **k: seen.append(state))
    for state in (open_, closed):
        quest_travel.quickest_start(state, NS(position=Vec3(0, 0, 0)), Vec3(3000, 0, 0), location=None, driver=None, nav=None,
                                    now=None, capture=lambda: closed)
    assert seen == [closed, closed]


def test_flights_are_known_before_he_sets_out_for_a_giver(monkeypatch):
    """Live 20270101-182339: 3,000 yards on foot from Thunder Bluff; the flight paths were loaded after the walk."""
    from wotlkbuddy.questing import flightpath_discovery, goal_commitment, local_offers
    order, state = [], NS(quests=(), player=NS(guid='p', level=18))
    monkeypatch.setattr(goal_commitment, 'errand_waits', lambda *a: False)
    monkeypatch.setattr(goal_commitment, 'current_goal', lambda *a: None)
    monkeypatch.setattr(flightpath_discovery, 'load_flight_memo', lambda *a, **k: order.append('flights'))
    monkeypatch.setattr(local_offers, 'collect_profile_offers', lambda **k: order.append('givers') or {'x': (1,)})
    local_offers.run_offer_phase(NS(only='quests'), profile=None, location=None, cap=lambda: state, driver=None, nav=None,
                                 db=object(), pid=1, hud=None, set_native_status=None, report={}, log=print)
    assert order == ['flights', 'givers']
