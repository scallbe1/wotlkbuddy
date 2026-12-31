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


def test_a_giver_he_has_just_asked_is_not_stopped_for(db):
    """Live 20261227-163625: Senani and the Warsong Scout had nothing, and stopped the next trip anyway."""
    state = mage(493)
    entry = next(e for e, name, _, _ in way.known_givers(state, db, at(ON_THE_ROAD)) if name == 'Deathstalker Lesh')
    way.asked(state, db, at(ON_THE_ROAD), entry)
    assert way.passing_giver(state, at(ON_THE_ROAD), destination=LYDON, spawns=db, log=print)[0] is state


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


def test_the_wanted_quest_can_be_done_once_it_is_in_the_journal(db):
    state, here = mage(549), at(Vec3(-33, -928, 55))
    state.quests[0].objectives = tuple(
        NS(kind='monster', description=f'{who} slain: 0/10', complete=False)
        for who in ('Syndicate Rogue', 'Syndicate Watchman'))
    empty = QuestingProfile('Silverpine', '', (), (), (), 0, 0, ())
    profile = augment_profile(empty, state, here, db)
    steps = [s for s in profile.steps if s.quest_id == 549]
    assert [(s.objective_type, s.entry, s.count) for s in steps if s.kind == 'objective'] == [
        ('KillMob', 2260, 10), ('KillMob', 2261, 10)]
    assert [s.entry for s in steps if s.kind == 'turnin'] == [2215]


class Reader:
    """He stands beside a poster; only what is in front of him can be hovered."""

    def __init__(self, x, y, facing):
        from wotlkbuddy.live.control import _MOVEMENT_SCANCODES as codes
        self.x, self.y, self.facing, self.at = x, y, facing, 0.
        self.keys = {codes['turn-right']: -3., codes['turn-left']: 3., codes['backward']: None}
        self.held, self.cursor, self.clicked, self.probes, self.swept = {}, None, False, 0, False
        self.driver = NS(keyboard=self, interact=lambda: None, emergency_stop_requested=lambda: False,
                         wow_is_foreground=lambda: True, sweep_turn_and_interact=self.sweep)
        self.mouse = NS(move=self.move, right_click=self.click)

    def sleep(self, seconds):
        self.at += seconds

    def sweep(self):
        self.swept = True

    def move(self, x, y):
        self.cursor, self.probes = (x, y), self.probes+1

    def click(self):
        self.clicked = self.sees()

    def key_down(self, code):
        self.held[code] = self.at

    def key_up(self, code):
        from math import cos, sin
        held = self.at-self.held.pop(code)
        if self.keys[code] is None:
            self.x -= 4.5*held*cos(self.facing)
            self.y -= 4.5*held*sin(self.facing)
        else:
            self.facing += self.keys[code]*held

    def bearing(self):
        from math import atan2, cos, sin
        d = atan2(-self.y, -self.x)-self.facing
        return abs(atan2(sin(d), cos(d)))

    def sees(self):
        from math import hypot
        return (self.cursor is not None and abs(self.cursor[0]-.5) < .05 and self.bearing() < .2
                and hypot(self.x, self.y) > 2.5)

    def capture(self):
        return NS(truncated=False, dialog=NS(kind='detail' if self.clicked else 'none'),
                  mouse_world_name='Dangerous!' if self.sees() else '',
                  player=NS(guid='me', dead=False, target_name='', target_guid=''))

    def read(self, monkeypatch):
        from wotlkbuddy.live import face_point
        from wotlkbuddy.questing import npc_visit
        monkeypatch.setattr(face_point.face_point, '__kwdefaults__', {'sleep': self.sleep})
        where = lambda s: (1, NS(position=Vec3(self.x, self.y, 0), x=self.x, y=self.y, z=0, facing_rad=self.facing, map_id=0))
        look = lambda: npc_visit.look_at_object(Vec3(0, 0, 0), capture=self.capture, driver=self.driver,
                                                world_position=where, sleep=self.sleep, log=print)
        return npc_visit.open_object_giver_dialog(self.capture, self.driver, self.sleep, lambda: self.at, print,
                                                  name='Dangerous!', mouse=self.mouse, look=look)


@pytest.mark.parametrize('facing', [0., 1.2, 2.9, -2.])
def test_he_turns_to_the_poster_before_looking_for_it(monkeypatch, facing):
    reader = Reader(-.9, .6, facing)      # a yard from it, as at Tarren Mill
    assert reader.read(monkeypatch) is not None
    assert reader.probes <= 3 and not reader.swept and reader.at < 12


def test_bears_he_can_beat_are_hunted_first(monkeypatch):
    """Gray Bear Tongue: Gray (21-22), Vicious (22-23), Elder (25-26), Big Samras (rare elite)."""
    from wotlkbuddy.questing import lost_fights
    monkeypatch.setattr(lost_fights, '_LOST', {})
    monkeypatch.setattr(lost_fights, '_SAID', {})
    tongues, logs = (2351, 2354, 2356, 14280), []
    him = lambda level: NS(guid='me', level=level)
    assert lost_fights.worth_hunting(him(22), tongues, logs.append) == (2351, 2354)
    lost_fights.worth_hunting(him(22), tongues, logs.append)
    assert len(logs) == 1
    assert lost_fights.worth_hunting(him(24), tongues) == (2351, 2354, 2356)
    lost_fights._LOST[('me', 24)] = {2356: 'Elder Gray Bear'}
    assert 2356 not in lost_fights.worth_hunting(him(24), tongues)
    assert lost_fights.worth_hunting(him(18), (2356,)) == (2356,), 'the only source is still tried'


def test_a_giver_on_his_round_is_met_where_he_is_seen(db):
    """Gordo walks a round of 1,080 yards: met where he is seen, and otherwise waited for on his round."""
    start, seen_at = Vec3(2242, 599, 34), Vec3(2150, 900, 30)
    gordo = NS(guid='0xF1300029AA000001', entry=10666, health=50, position=seen_at)
    empty, there = (NS(awareness=NS(read=lambda *_, rows=rows: rows)) for rows in ((), (gordo,)))
    state = mage()
    assert way.met_now(10666, state, at(start), driver=empty, spawns=db, at=start) == start
    assert way.met_now(10666, state, at(start), driver=there, spawns=db, at=start) == seen_at
    assert way.met_now(1515, state, at(start), driver=empty, spawns=db, at=start) == start      # stands still
    way._known.update(givers=((10666, 'Gordo', start, "Gordo's Task"),))
    known = way.known_givers
    try:
        way.known_givers = lambda *_: way._known['givers']
        passing = lambda place, driver: way.passing_giver(
            state, at(place), destination=Vec3(2278, 296, 35), spawns=db, driver=driver, log=lambda _: None)
        for place, driver in ((start, empty), (Vec3(2155, 910, 30), there)):
            way._met.clear()
            with pytest.raises(DeliverySliceExpired):
                passing(place, driver)
        way._met.clear()
        assert passing(Vec3(2155, 910, 30), empty)[0] is state      # neither he nor his start is near
    finally:
        way.known_givers = known
