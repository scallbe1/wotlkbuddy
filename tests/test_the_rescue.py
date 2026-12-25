"""The Rescue (498): two prisoners, a key from a jailor for each, after Battle of Hillsbrad."""
from dataclasses import replace
from pathlib import Path

import pytest
from test_postquest_v021 import snap

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import object_prerequisites as op
from wotlkbuddy.questing.gameobject_quests import next_active_gameobject_quest
from wotlkbuddy.questing.profile import load_questing_profile
from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, distant_objective_spawns, nearest_objective_spawns

ROOT = Path(__file__).parents[1]
DRULL, TOGTHAR, ESTON, MARLGEN = 1721, 1722, 2427, 2428
KRUSK = Vec3(-40.6782, -956.998, 56.2796)
BATTLE = QuestRecord(527, 24, False, 'Battle of Hillsbrad',
                     (QuestObjective(1, False, 'monster', 'Farmer Ray slain: 0/1'),))


@pytest.fixture(scope='module')
def profile():
    return load_questing_profile(ROOT/'src/wotlkbuddy/questing_profiles/Profile v3/Horde'
                        '/Classic (12-58)_Hillsbrad Foothills (29-30).xml')


def rescue(drull=False, togthar=False):
    return QuestRecord(498, 22, drull and togthar, 'The Rescue', (
        QuestObjective(1, drull, 'object', 'Rescue Drull'),
        QuestObjective(2, togthar, 'object', "Rescue Tog'thar")))


def chosen(profile, *quests):
    return next_active_gameobject_quest(profile, snap(quests=quests), map_id=0)


def test_togthar_upstairs_is_freed_before_drull_in_the_cellar(profile):
    first = chosen(profile, rescue())
    assert (first.quest_id, first.object_id, first.object_name) == (498, TOGTHAR, 'Locked ball and chain')
    assert chosen(profile, rescue(togthar=True)).object_id == DRULL
    assert chosen(profile, rescue(drull=True)).object_id == TOGTHAR
    assert chosen(profile, rescue(True, True)) is None


def test_it_waits_until_battle_of_hillsbrad_is_handed_in(profile):
    assert chosen(profile, BATTLE, rescue()) is None
    assert chosen(profile, replace(BATTLE, complete=True), rescue()) is None


def test_krusk_gives_it_and_takes_it_back(profile):
    steps = [(s.kind, s.entry) for s in profile.steps if s.quest_id == 498]
    assert steps == [('pickup', 2229), ('objective', TOGTHAR), ('objective', DRULL), ('turnin', 2229)]


@pytest.mark.parametrize('prisoner,key,jailor', [(DRULL, 3467, ESTON), (TOGTHAR, 3499, MARLGEN)])
def test_both_places_of_each_jailor_are_searched_from_town(prisoner, key, jailor):
    needed = op.prerequisite_for(498, prisoner)
    assert (needed.item_id, needed.source_entry) == (key, jailor)
    spawns = CreatureSpawnDatabase(ROOT/'datadb/CreatureSpawns.db')
    there = distant_objective_spawns(spawns, entry=jailor, map_id=0, origin=KRUSK,
                                     hotspots=(needed.landmark.position,))
    assert there                                    # the keep is out of the local search's reach
    once_inside = nearest_objective_spawns(spawns, entry=jailor, map_id=0, origin=there[0].position,
                                           hotspots=(), radius=360, limit=40)
    assert len(once_inside) == 2


def test_the_second_prisoner_does_not_stop_the_first_key(profile):
    asked = []

    def chat(command):
        asked.append(command)

    def capture():
        return replace(snap(quests=(rescue(),)), tracked_item_id=3499 if asked else None,
                       tracked_item_count=1 if asked else None, tracked_item_name=None)

    def fetch(prisoner, using):
        return op.collect_prerequisite_item(op.prerequisite_for(498, prisoner), profile=using, pid=77,
            capture=capture, driver=type('D', (), {'chat': staticmethod(chat)}), nav=None, spawns=None,
            hunt=None, sleep=lambda _: None)

    assert fetch(TOGTHAR, profile) is None          # key in his bags: no fight
    assert asked == ['/wbttrack 3499']
    odd = replace(profile, quests=tuple(
        replace(q, objectives=(q.objectives[1], replace(q.objectives[0], entry=999))) if q.quest_id == 498 else q
        for q in profile.quests))
    with pytest.raises(LiveControlError):           # an object without a key of its own is still refused
        fetch(TOGTHAR, odd)


def test_he_stays_with_one_prisoner_wherever_a_fight_leaves_him(profile):
    """Live 20261225-002557: the nearer of the two changed with every fight; he walked round the keep for 40 minutes."""
    from types import SimpleNamespace as NS

    from wotlkbuddy.questing.quest_priority import quest_ranker
    state = snap(quests=(rescue(),))

    def goes_to(where, risky=()):
        rank = quest_ranker(profile, state, NS(map_id=0, position=where))
        return next_active_gameobject_quest(
            profile, state, map_id=0, rank=lambda c: (c.object_id in risky, *rank(c))).object_id
    for where in (Vec3(-505., -1365., 54.), Vec3(-456., -1476., 92.), Vec3(-614., -1362., 63.), Vec3(-519., -1502., 72.)):
        assert goes_to(where) == TOGTHAR
    assert goes_to(Vec3(-505., -1365., 54.), risky=(TOGTHAR,)) == DRULL     # he has just died up there


def test_the_recorded_way_serves_every_side_of_the_chain():
    """Live 20261225-002557, 41m20s: 46 yards from the back wall, he was sent round by the front gate."""
    from wotlkbuddy.questing.recorded_clear import route_to
    assert route_to(0, Vec3(-443.35, -1486.60, 92.08))
    for x, y in ((2.5, 0), (-2.5, 0), (0, 2.5), (0, -2.5), (1.8, -1.8)):
        assert route_to(0, Vec3(-445.851 + x, -1486.69 + y, 92.085))
    assert route_to(0, Vec3(-485.26, -1343.86, 53.65)) is not route_to(0, Vec3(-445.851, -1486.69, 92.085))
