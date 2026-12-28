"""The operator 20261226: 'find him other solo quests he can do at 25'. They are all in Kalimdor."""
from math import atan2, cos, hypot, sin
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.elevator import PlatformPose, to_world
from wotlkbuddy.questing import crossing as cr
from wotlkbuddy.questing.elevator_ride import KEY_FORWARD, KEY_LEFT, KEY_RIGHT
from wotlkbuddy.questing.profile import bundled_questing_profiles, choose_quest_profile

OUT = cr.crossings()[0]
HELD = (480, 509, 567)


def journal(*ids, level=25, done=()):
    return NS(player=NS(guid='me', level=level, dead=False, in_combat=False),
              resources=NS(race_token='Scourge', class_token='MAGE'),
              quests=tuple(NS(quest_id=i, complete=i in done, objectives=(NS(done=False, kind='item', description='x: 0/1'),))
                           for i in ids))


def spec(quest_id):
    return NS(quest_id=quest_id, objectives=(NS(kind='CollectItem', entry=1),))


def test_the_docks_are_the_two_ends_of_one_line():
    back = cr.crossings()[1]
    assert (OUT.from_map, OUT.to_map, back.from_map, back.to_map) == (0, 1, 1, 0)
    assert OUT.transport == back.transport and OUT.dock == back.far_dock and OUT.far_dock == back.dock
    for c in (OUT, back):
        assert hypot(c.wait.x-c.stand.x, c.wait.y-c.stand.y) < 12 and abs(c.wait.z-c.stand.z) < 1


def test_he_goes_when_everything_here_waits_for_a_higher_level():
    root, profile = bundled_questing_profiles(), NS(quests=tuple(map(spec, HELD+(546,))), steps=(NS(kind='turnin', quest_id=546),))
    assert cr.due(profile, journal(*HELD), 0, root) == OUT
    assert cr.due(profile, journal(*HELD, 546), 0, root) is None                  # work left here
    assert cr.due(profile, journal(*HELD, 546, done=(546,)), 0, root) is None     # a hand-in left here
    assert cr.due(profile, journal(*HELD, level=26), 0, root) is None             # Dangerous! is due at 26
    assert cr.due(profile, journal(*HELD), 1, root) is None                       # he is there
    assert cr.due(profile, journal(level=30), 1, root) == cr.crossings()[1]       # Hillsbrad (29-30)


def test_quests_left_behind_do_not_choose_his_profile_over_there():
    choose = lambda map_id: choose_quest_profile(bundled_questing_profiles(), level=25, race='Undead',
                                                 journal_quest_ids=(532, 567), map_id=map_id).name
    assert 'Hillsbrad' in choose(0) and 'Barrens' in choose(1)


class Trip:
    """A zeppelin that comes to one dock, crosses behind a loading screen and stops at the other."""
    def __init__(self, at_dock=(40., 100.), over=160.):
        self.t, self.place, self.facing, self.on, self.keys = 0., OUT.wait, 0., False, set()
        self.at_dock, self.over, self.crossed = at_dock, over, False

    def map(self):
        self.crossed = self.crossed or self.on and self.t >= self.over
        return 1 if self.crossed else 0

    def platform(self, dock):
        near = (self.at_dock[0] <= self.t < self.at_dock[1] if dock == OUT.dock and self.map() == 0
                else self.t >= self.over+30 and self.map() == 1 and dock == OUT.far_dock)
        return PlatformPose(dock.x, dock.y, dock.z, 2.87 if dock == OUT.dock else 4.81) if near else None

    def sleep(self, seconds):
        self.t += seconds
        pose = self.platform(OUT.dock if self.map() == 0 else OUT.far_dock)
        turn = 3.1416*seconds*((KEY_LEFT in self.keys)-(KEY_RIGHT in self.keys))
        self.facing = atan2(sin(self.facing+turn), cos(self.facing+turn))
        if KEY_FORWARD in self.keys:
            step = 7.*seconds
            self.place = Vec3(self.place.x+step*cos(self.facing), self.place.y+step*sin(self.facing), self.place.z)
        if pose is None:
            return
        world, facing = (to_world(self.place, self.facing, pose) if self.on else (self.place, self.facing))
        stand = OUT.stand if self.map() == 0 else cr.crossings()[1].stand
        on = hypot(world.x-stand.x, world.y-stand.y) < 4.
        if on and not self.on:
            c, s, dx, dy = cos(pose.yaw), sin(pose.yaw), world.x-pose.x, world.y-pose.y
            self.place, self.facing = Vec3(dx*c+dy*s, -dx*s+dy*c, world.z-pose.z), facing-pose.yaw
        elif self.on and not on:
            self.place, self.facing = world, facing
        self.on = on

    def io(self):
        def guard():
            if self.over <= self.t < self.over+20:
                raise RuntimeError('loading screen')

        def position():
            guard()
            return self.place, self.facing
        return NS(pose=self.platform, position=position, guard=guard, now=lambda: self.t, sleep=self.sleep,
                  stop_check=lambda: None, seen=lambda: 'not in sight', map_id=self.map,
                  keyboard=NS(key_down=self.keys.add, key_up=self.keys.discard))


def test_he_steps_on_rides_through_the_loading_screen_and_steps_off():
    trip, said = Trip(), []
    cr.ride(trip.io(), OUT, log=said.append)
    assert trip.map() == 1 and hypot(trip.place.x-OUT.get_off.x, trip.place.y-OUT.get_off.y) < 6
    assert any('Aboard' in line for line in said) and 'Ashore on map 1' in said[-1]


def test_one_that_is_already_there_may_leave_any_second():
    trip = Trip(at_dock=(-5., 50.), over=9e9)
    with pytest.raises(cr.CrossingFailed, match='did not come'):
        cr.ride(trip.io(), OUT, log=lambda _: None, seconds=200)
    assert trip.place == OUT.wait and not trip.on


def test_quests_worth_next_to_nothing_are_not_fetched():
    import xml.etree.ElementTree as ET
    from wotlkbuddy.questing.realm_quest_catalog import RealmQuestCatalog
    node = lambda level: ET.fromstring(
        f'<Quest id="1" title="X" minLevel="1" level="{level}" maxLevel="0" raceMask="0" classMask="0" questType="2" '
        'disabled="false"><Requirements PrevQuestID="0" ExclusiveGroup="0" NextQuestID="0"/></Quest>')

    def ok(level):
        catalog = RealmQuestCatalog({1: node(level)}, 'test')
        state = journal()
        state.quest_completions = ()
        return catalog.discovery_eligible(catalog[1], state, set(), set())
    assert not ok(9) and not ok(17) and ok(18) and ok(25) and ok(-1)


def test_with_nothing_left_to_do_he_looks_further_but_not_in_enemy_towns(monkeypatch):
    import xml.etree.ElementTree as ET
    from wotlkbuddy.questing import realm_profile
    from wotlkbuddy.questing.profile import QuestingProfile
    from wotlkbuddy.questing.realm_quest_catalog import RealmQuestCatalog

    def node(quest_id, giver, mask=0):
        return ET.fromstring(
            f'<Quest id="{quest_id}" title="Q{quest_id}" minLevel="1" level="20" maxLevel="0" raceMask="{mask}" '
            'classMask="0" questType="2" disabled="false"><LogDescription>Speak to X.</LogDescription>'
            '<Requirements PrevQuestID="0" ExclusiveGroup="0" NextQuestID="0"/>'
            f'<Receiver kind="creature" entry="{giver}" name="N"/><Giver kind="creature" entry="{giver}" name="N"/>'
            '<Objectives><Objective type="no_numeric_objective"/></Objectives></Quest>')
    sida, mankrik = 2111, 3432          # Menethil Harbor; the Crossroads
    nodes = {1: node(1, sida), 2: node(2, mankrik), 3: node(3, sida, mask=690)}
    monkeypatch.setattr(realm_profile, 'metadata_for', lambda db: RealmQuestCatalog(nodes, 'test'))
    db = NS(find=lambda entry, map_id, limit: (NS(position=Vec3(2700., 0., 0.)),))
    state = journal()
    state.truncated, state.quest_completions = False, ()
    empty, here = QuestingProfile('zone', 'x.xml', (), (), (), .2, 2, ()), NS(map_id=1, position=Vec3(0., 0., 0.))
    found = lambda **k: {s.quest_id for s in realm_profile.augment_profile(empty, state, here, db, **k).steps}
    assert found() == set() and found(pickup_radius=4000.) == {2, 3}


def test_the_trip_to_the_zeppelin_may_fly(monkeypatch):
    """Live 20261226-180452: he set off on foot, through the Plaguelands, his flight paths not loaded in that phase."""
    from wotlkbuddy.questing import flightpath_discovery, local_offers
    seen = []
    monkeypatch.setattr(local_offers, 'collect_profile_offers', lambda **k: {})
    monkeypatch.setattr(local_offers, 'escort_follower', lambda *a, **k: None)
    monkeypatch.setattr(flightpath_discovery, 'load_flight_memo', lambda *a, driver, **k: setattr(driver, 'flight_memo', {}))
    monkeypatch.setattr(cr, 'change_continent', lambda *, driver, **k: seen.append(driver.flight_memo) or True)
    state, driver = journal(*HELD), NS()
    local_offers.run_offer_phase(
        NS(only='quests', _local_offer_memory={}, _goal_memory={}), profile=NS(quests=(), steps=()), location=None,
        cap=lambda: state, driver=driver, nav=None, db=object(), pid=1, hud=None, set_native_status=None, report={},
        log=lambda _: None, profiles_root='x')
    assert seen == [{}]


def test_a_lower_quest_nearer_than_his_work_is_known_an_escort_too(monkeypatch):
    """Live 20261228-063455: from Ratchet he left for Egg Hunt (22), 2600 yards; Gilthares (20) was 1150 away."""
    import xml.etree.ElementTree as ET
    from wotlkbuddy.questing import realm_profile
    from wotlkbuddy.questing.profile import QuestingProfile, QuestSpec
    from wotlkbuddy.questing.realm_quest_catalog import RealmQuestCatalog

    def node(quest_id, giver, level):
        return ET.fromstring(
            f'<Quest id="{quest_id}" title="Q{quest_id}" minLevel="1" level="{level}" maxLevel="0" raceMask="690" '
            'classMask="0" questType="2" disabled="false"><LogDescription>Safely escort X.</LogDescription>'
            '<Requirements PrevQuestID="0" ExclusiveGroup="0" NextQuestID="0" SpecialFlags="2"/>'
            f'<Receiver kind="creature" entry="{giver}" name="N"/><Giver kind="creature" entry="{giver}" name="N"/>'
            '<Objectives><Objective type="no_numeric_objective"/></Objectives></Quest>')
    gilthares, nobody = 3465, 3432          # one with a known escort route, one without
    nodes = {1: node(1, gilthares, 20), 2: node(2, gilthares, 22), 3: node(3, nobody, 20)}
    monkeypatch.setattr(realm_profile, 'metadata_for', lambda db: RealmQuestCatalog(nodes, 'test'))
    db = NS(find=lambda entry, map_id, limit: (NS(position=Vec3(1150., 0., 0.)),))
    here = NS(map_id=1, position=Vec3(0., 0., 0.))

    def found(work):
        state = journal()
        state.quests = (NS(quest_id=868, level=22, complete=False),)
        state.truncated, state.quest_completions = False, ()
        eggs = QuestSpec(868, 'Egg Hunt', (NS(kind='CollectItem', entry=1, hotspots=(Vec3(work, 0., 0.),)),))
        zone = QuestingProfile('zone', 'x.xml', (eggs,), (), (), .2, 2, ())
        return {s.quest_id for s in realm_profile.lower_quests_on_the_way(zone, state, here, db).steps}
    assert found(2600.) == {1}
    assert found(900.) == found(300.) == set()          # his work is nearer than the giver
