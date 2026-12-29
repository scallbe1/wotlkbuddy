"""Live 20261229-053000: two hours in front of a robot, an hour in the Barrens after Hillsbrad's flowers."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.standstill import NOTHING_CHANGED, Standstill, watched
from wotlkbuddy.questing import quest_strikes, realm_profile
from wotlkbuddy.questing.group_quests import not_for_him
from wotlkbuddy.questing.profile import bundled_questing_profiles, load_questing_profile, select_quest_profile


def view(**kw):
    player = dict(guid='me', level=30, health=665, in_combat=False, target_guid='', map_x=.2, map_y=.3, zone_name='x', dead=False)
    player.update({k: v for k, v in kw.items() if k in player})
    return NS(player=NS(**player), resources=NS(mana=kw.get('mana', 9), free_bag_slots=9, money_copper=9),
              current_cast_name=None, quests=())


def test_nothing_changing_for_minutes_ends_what_he_is_doing():
    clock, shown = [0.], [view()]
    look = watched(lambda: shown[0], now=lambda: clock[0])
    look()
    clock[0] = NOTHING_CHANGED-1
    look()
    shown[0] = view(mana=10)                    # he drinks
    look()
    clock[0] += NOTHING_CHANGED-1
    look()
    clock[0] += 1
    with pytest.raises(Standstill):
        look()
    look()                                      # what he does next has its own minutes
    shown[0] = view(dead=True)
    for _ in range(3):
        clock[0] += NOTHING_CHANGED
        look()


def test_the_quest_that_held_him_there_goes_behind_the_others():
    quest = NS(quest_id=7, title='x', complete=False, objectives=())
    state, memory = NS(**{**vars(view()), 'quests': (quest,)}), {}
    assert not quest_strikes.record_strike(state, 7, memory, quest_strikes.LiveControlError('no way'), log=lambda _: None)
    assert quest_strikes.record_strike(state, 7, memory, Standstill('nothing has changed'), log=lambda _: None)
    assert ('me', 7) in memory


def test_a_profile_for_the_other_continent_is_not_worked_here():
    path = select_quest_profile(bundled_questing_profiles(), level=30, race='Undead', class_name='Mage')
    hillsbrad = load_questing_profile(path)
    assert 'Hillsbrad' in hillsbrad.name
    here = realm_profile.on_this_continent(hillsbrad, 1, lambda _: None)
    assert not here.quests and not here.steps and not here.vendors
    assert realm_profile.on_this_continent(hillsbrad, 0, lambda _: None) is hillsbrad
    no_place = replace(hillsbrad, source_path='nowhere.xml')
    assert realm_profile.on_this_continent(no_place, 1, lambda _: None) is no_place


def test_a_quest_that_needs_a_robot_steered_is_left_alone():
    assert not_for_him(9433, 30) and not_for_him(9434, 30)


def test_he_walks_to_the_edge_nearest_the_place():
    from wotlkbuddy.questing import leap_quests as L
    from wotlkbuddy.questing.scout_quests import scout_places
    place = scout_places()[1149]
    ground = lambda _map, p: Vec3(p.x, p.y, 100.) if p.x > place.position.x+24 and abs(p.z-100.) < 6 else None
    nav = NS(nearest_point=ground, find_path=lambda _map, a, b: (a, b))
    where = NS(map_id=1, position=Vec3(-4884.5, -1596.2, 101.2))        # where he was put, 48 yards from the place
    assert L.on_the_ledge(where, place)
    edge = L.lip(place, where, nav)
    assert 24 < edge.x-place.position.x < 30 and L.lip(place, where, NS(nearest_point=lambda *_: None)) is None


def test_a_lift_on_the_way_to_a_place_is_ridden(monkeypatch):
    from wotlkbuddy.questing import session_objectives
    refused = 'Route requires unverified vertical transport at leg 18: (-5405.8,-2496.6,89.3) -> (-5406.6,-2512.0,-40.4); x'
    rides, report = [], {}

    def scout(*a, **k):
        raise quest_strikes.LiveControlError(refused)
    monkeypatch.setattr('wotlkbuddy.questing.capture_session.maybe_run_capture', lambda *a, **k: False)
    monkeypatch.setattr('wotlkbuddy.questing.scout_quests.maybe_run_scout', scout)
    monkeypatch.setattr('wotlkbuddy.questing.capture_session.ride_on_the_way', lambda *a, **k: rides.append(a[2]) or True)
    here = NS(map_id=1, position=Vec3(-5400., -2490., 89.))
    assert session_objectives.capture_or_scout(NS(), None, db=None, location=lambda: (view(), here), state=None, current=None,
                                               cap=None, driver=None, nav=NS(find_path=lambda *a: [1]), pid=1,
                                               report=report, log=lambda _: None) is True
    assert rides == [Vec3(-5406.6, -2512., -40.4)] and report['elevator_ride']
