"""Run 20261223-182326: a giver passed on the road, two posters and the hearthstone.

Checked against the exported realm data that ships with the bot.
"""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import givers_on_the_way as way
from wotlkbuddy.questing import hearth
from wotlkbuddy.questing.npc_catalog import profile_object_givers
from wotlkbuddy.questing.profile import QuestingProfile
from wotlkbuddy.questing.realm_profile import augment_profile
from wotlkbuddy.questing.return_turnin import DeliverySliceExpired
from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase

SPAWNS = Path(__file__).resolve().parents[1]/'datadb'/'CreatureSpawns.db'
LESH, LYDON, SHAY = Vec3(-611.3, 401.5, 83.1), Vec3(-6.6, -899.4, 57.6), Vec3(-5, -942, 57)
ON_THE_ROAD = Vec3(-582, 402, 80)
SEPULCHER = Vec3(511, 1636, 126)


@pytest.fixture
def db():
    with CreatureSpawnDatabase(SPAWNS) as found:
        yield found


@pytest.fixture(autouse=True)
def fresh_run():
    way._met.clear()
    way._known.clear()


def mage(*quests, done=(), combat=False):
    return NS(player=NS(guid='me', level=21, in_combat=combat, dead=False), truncated=False,
              resources=NS(race_token='Scourge', class_token='MAGE'), professions=(), reputations=(),
              quests=tuple(NS(quest_id=q, complete=False, level=22, objectives=()) for q in quests),
              quest_completions=tuple((q, True) for q in done),
              hearth=NS(bind_name='The Sepulcher', bind_map_id=None))


def at(point):
    return NS(position=point, map_id=0)


def test_he_stops_for_a_giver_beside_the_road_once(db):
    logs = []
    passing = lambda state: way.passing_giver(state, at(ON_THE_ROAD), destination=LYDON, spawns=db, log=logs.append)
    with pytest.raises(DeliverySliceExpired):
        passing(mage(493))
    assert 'Deathstalker Lesh' in logs[0] and 'Time To Strike' in logs[0]
    state = mage(493)
    assert passing(state)[0] is state, 'a giver he could not use must not stop every trip'


@pytest.mark.parametrize('state,place', [
    (mage(493, 494), ON_THE_ROAD),                    # already has it
    (mage(493, combat=True), ON_THE_ROAD),            # never in a fight
    (mage(493), Vec3(-670, 62, 48)),                  # nobody near
    (mage(493), Vec3(-40, -880, 57)),                 # the receiver's own town: after the hand-in
])
def test_he_walks_on_otherwise(db, state, place):
    assert way.passing_giver(state, at(place), destination=LYDON, spawns=db, log=print)[0] is state


def test_wanted_posters_are_quest_givers(db):
    empty = QuestingProfile('Silverpine', '', (), (), (), 0, 0, ())
    state, here = mage(496, 501, 527, 498), at(Vec3(-33, -928, 55))
    profile = augment_profile(empty, state, here, db)
    posters = profile_object_givers(profile=profile, telemetry=state, origin=here.position, map_id=0, spawns=db)
    # Not 'Dangerous!' (level 28) beside it: like any quest that far above him, later.
    assert [(g.entry, g.role) for g in posters] == [(1763, 'object')]
    assert posters[0].distance < 20


def hearth_run(monkeypatch, db, ends, bound=SEPULCHER, bind_name='The Sepulcher', memory=None):
    from wotlkbuddy.questing import hearth_travel, quest_batching
    walked = []
    monkeypatch.setattr(hearth, 'walk_and_bind', lambda inn, *a, **k: walked.append(inn['name']) or True)
    monkeypatch.setattr(hearth_travel, 'bound_anchor', lambda *a: (6739, bound) if bound else None)
    monkeypatch.setattr(quest_batching, 'receiver_position', lambda profile, qid: ends.get(qid))
    state = mage(*ends)
    state.hearth.bind_name = bind_name
    driver = NS(hearth_memory={'bind_entry': 'known'} if memory is None else memory)
    hearth.move_hearth_to_quests(profile=None, cap=None, driver=driver, nav=None, spawns=db,
                                 location=lambda: (state, at(Vec3(-33, -928, 55))), pid=1, log=lambda m: None)
    return walked


def test_the_hearthstone_follows_his_quests_to_the_new_town(monkeypatch, db):
    assert hearth_run(monkeypatch, db, {496: LYDON, 501: LYDON, 480: SEPULCHER}) == ['Innkeeper Shay']
    assert hearth_run(monkeypatch, db, {496: LYDON, 501: LYDON}, bound=None) == ['Innkeeper Shay']


def test_the_hearthstone_stays_when_his_quests_are_still_there(monkeypatch, db):
    assert hearth_run(monkeypatch, db, {493: LYDON}) == [], 'one errand here is not a move'
    assert hearth_run(monkeypatch, db, {496: LYDON, 501: LYDON, 1: SEPULCHER, 2: SEPULCHER}) == []
    assert hearth_run(monkeypatch, db, {496: LYDON, 501: LYDON}, memory={'bind_entry': 2388}) == []
