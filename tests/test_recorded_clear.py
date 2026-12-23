"""The operator's climb of Fenris Keep as a script (recorded_clear.py).

Live 20261223-050438: he had the right Rot Hide targeted, watched it for
twenty seconds without a shot, walked into its patrol and died to two.
"""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import recorded_clear as rc, sight
from wotlkbuddy.questing.encounter import Enemy

SHELF = Vec3(971.939, 704.891, 85.)


@pytest.fixture(autouse=True)
def no_walls(monkeypatch):
    sight._sight.cache_clear(); sight._shot.cache_clear()
    monkeypatch.setattr(sight, 'wall_atlas', lambda: None)
    yield
    sight._sight.cache_clear(); sight._shot.cache_clear()


def test_the_recording_is_the_route_to_the_shelf():
    route = rc.route_to(0, SHELF)
    stands = [s for s in route if s.target is not None]
    assert len(route) > 100 and len(stands) == 27
    assert all(s.point.distance_to(s.target) <= rc.SHOT_YARDS + .5 for s in stands)
    assert route[-1].point.distance_to(SHELF) < 2.8
    assert not rc.route_to(1, SHELF) and not rc.route_to(0, Vec3(0., 0., 0.))


def straight(m, a, b):
    return [a, b]


def test_he_joins_at_a_stand_and_only_when_he_can_walk_there():
    route, nav = rc.route_to(0, SHELF), NS(find_path=straight)
    middle = rc.join(route, nav, NS(map_id=0, position=Vec3(992.5, 704., 61.)))
    assert route[middle].target is not None
    # Resurrected outside the keep's north-east wall: on no floor of the route within a walk.
    round_the_keep = NS(find_path=lambda m, a, b: [a, Vec3(1080., 802., 50.), b])
    assert rc.join(route, round_the_keep, NS(map_id=0, position=Vec3(1040., 722., 57.5))) is None


def mob(guid, x, level=18, entry=1943, health=417):
    return Enemy(guid, entry, 'Raging Rot Hide', Vec3(x, 0., 0.), level, 'normal', health)


class Scene:
    """A straight corridor; whatever he shoots at dies, unless told otherwise."""

    def __init__(self, monkeypatch, mobs, *, route, pull_works=True):
        self.mobs, self.me, self.shots, self.clock, self.seq = list(mobs), Vec3(0., 0., 0.), [], 0., 0
        self.health, self.target, self.rests, self.fighting = 382, '', 0, False
        self.driver = NS(keyboard=None, guard_routes={}, emergency_stop_requested=lambda: False,
                         wow_is_foreground=lambda: True, on_aggro=self.fight, combat_position=lambda s: None,
                         face_combat_target=lambda s: self.state(),
                         awareness=NS(survey=lambda s, w, probe: (s, tuple(self.mobs), ()), acquire=self.acquire))
        monkeypatch.setattr('wotlkbuddy.live.face_point.face_point', lambda p, **k: self.state())

        def pull(state, guid, entry, *, defend, **k):
            self.shots.append((guid, round(self.me.x)))
            if not pull_works:
                return self.state()
            self.fighting = True
            return defend(self.state())
        monkeypatch.setattr('wotlkbuddy.questing.threat_scan.execute_preemptive_pull', pull)
        monkeypatch.setattr('wotlkbuddy.combat.mage_supplies.maintain_mage_supplies', self.eat)
        self.clear = rc.Clear(route, driver=self.driver, nav=NS(find_path=straight), travel=self.travel,
                              sample=self.sample, sleep=self.wait, log=lambda m: None, now=lambda: self.clock)

    def wait(self, seconds):
        self.clock += seconds

    def state(self):
        self.seq += 1
        return NS(sequence=self.seq, resources=NS(mana=1260, max_mana=1260), combat_target=None,
                  player=NS(level=21, health=self.health, max_health=382, in_combat=self.fighting, target_guid=self.target))

    def sample(self):
        return self.state(), NS(position=self.me, map_id=0)

    def acquire(self, state, guid, entry):
        self.target = guid
        return self.state()

    def eat(self, **k):
        self.rests += 1
        self.health = 382

    def fight(self, state):
        self.mobs = [m for m in self.mobs if m.guid != self.target]
        self.health, self.fighting = 250, False
        return self.state()

    def travel(self, path, *, on_threat, **k):
        for i, p in enumerate(path):
            self.me = p
            if on_threat:
                on_threat(*self.sample(), path[i + 1:])
        return NS(stopped_reason='complete')


CORRIDOR = tuple(rc.Stop(Vec3(float(x), 0., 0.)) for x in range(0, 85, 4))


def test_everyone_on_the_way_is_shot_from_range_and_he_rests_after_each(monkeypatch):
    scene = Scene(monkeypatch, [mob('a', 40.), mob('b', 70.)], route=CORRIDOR)
    scene.clear.run(0)
    assert [g for g, _ in scene.shots] == ['a', 'b'] and not scene.mobs
    assert scene.shots[0][1] <= 24 and scene.shots[1][1] <= 54       # never inside their notice range
    assert scene.rests == 2 and scene.me.x == 84.


def test_the_recorded_target_is_shot_from_the_recorded_stand(monkeypatch):
    route = (rc.Stop(Vec3(0., 0., 0.), 1943, Vec3(30., 0., 0.)), rc.Stop(Vec3(4., 0., 0.)))
    scene = Scene(monkeypatch, [mob('a', 30.)], route=route)
    scene.clear.run(0)
    assert scene.shots == [('a', 0)]


def test_a_pull_that_does_nothing_is_not_repeated_from_the_same_spot(monkeypatch):
    route = (rc.Stop(Vec3(0., 0., 0.), 1943, Vec3(30., 0., 0.)),)
    scene = Scene(monkeypatch, [mob('a', 30.)], route=route, pull_works=False)
    scene.clear.run(0)
    assert len(scene.shots) == 1


def test_a_broken_off_fight_is_taken_up_again(monkeypatch):
    scene = Scene(monkeypatch, [], route=CORRIDOR)
    scene.fighting, tries = True, []

    def fight(state):
        tries.append(1)
        if len(tries) < 3:
            raise LiveControlError('Two casts without confirmed damage')
        return scene.fight(state)
    scene.driver.on_aggro = fight
    assert not scene.clear.defend(scene.state()).player.in_combat and len(tries) == 3


def test_he_waits_for_the_patrol_and_not_for_ever(monkeypatch):
    scene = Scene(monkeypatch, [mob('a', 30.), Enemy('patrol', 1943, 'Raging Rot Hide', Vec3(10., 34., 0.), 18, 'normal', 417)],
                  route=CORRIDOR[:1])
    scene.driver.guard_routes = {(0, 1943): [(Vec3(10., 0., 0.), Vec3(10., 60., 0.)), (Vec3(10., 60., 0.), Vec3(10., 0., 0.))]}
    scene.clear.route = (rc.Stop(Vec3(0., 0., 0.), 1943, Vec3(30., 0., 0.)),)
    scene.clear.clear((), scene.clear.route[0])
    assert scene.clock >= rc.PATROL_WAIT and scene.shots


def walkable(monkeypatch, scene):
    """Forward pulses move him to the point he last faced, seven yards a second."""
    aim = []
    monkeypatch.setattr('wotlkbuddy.live.face_point.face_point', lambda p, **k: (aim.append(p), scene.state())[1])

    def pulse(driver, sleep, duration, direction):
        gap = scene.me.distance_to(aim[-1])
        scene.me = scene.me.step_towards(aim[-1], min(gap, 7. * duration))
    monkeypatch.setattr('wotlkbuddy.combat.mage_tactics.backward_pulse', pulse)


def test_he_shoots_and_drops_back_to_where_only_that_one_follows(monkeypatch):
    # From 24 yards the neighbour (12 yards nearer, off to the side) would see the fight; from further back not.
    scene = Scene(monkeypatch, [mob('a', 52.)], route=CORRIDOR)
    walkable(monkeypatch, scene)
    scene.me, scene.clear.index = Vec3(24., 0., 0.), 6
    fought = []
    scene.driver.on_aggro = lambda s: (fought.append(round(scene.me.x)), scene.fight(s))[1]
    a = scene.mobs[0]
    back = scene.clear.behind(scene.me, 14.)[-1]
    scene.clear.shoot(scene.state(), a, [a], back)
    assert scene.shots == [('a', 24)] and fought == [round(back[-1].x)] and fought[0] <= 13


def test_nobody_eats_on_a_patrols_way_or_walks_out_of_the_place(monkeypatch):
    """Live 20261223-060120: he ate on the stairs the patrol walks, and died there."""
    patrol = Enemy('p', 1943, 'Raging Rot Hide', Vec3(60., 30., 0.), 18, 'normal', 417)
    scene = Scene(monkeypatch, [patrol], route=CORRIDOR)
    scene.driver.guard_routes = {(0, 1943): [(Vec3(60., 30., 0.), Vec3(60., 0., 0.)), (Vec3(60., 0., 0.), Vec3(60., 30., 0.))]}
    scene.me, scene.clear.index, scene.health = Vec3(56., 0., 0.), 14, 200
    scene.clear.rest(scene.state())
    assert scene.rests == 1 and 56. - rc.QUIET_YARDS <= scene.me.x <= 60. - 15.


def test_the_shared_rest_leaves_the_climb_alone(monkeypatch):
    scene, seen = Scene(monkeypatch, [], route=CORRIDOR), []
    travel = scene.clear.travel
    scene.clear.travel = lambda *a, **k: (seen.append(scene.driver.rests_for_himself), travel(*a, **k))[1]
    scene.clear.run(0)
    assert seen and all(seen) and scene.driver.rests_for_himself is False


def test_noticed_as_he_sets_off_is_a_fight_and_not_the_end(monkeypatch):
    scene = Scene(monkeypatch, [], route=CORRIDOR)

    def travel(path, **k):
        scene.fighting = True
        raise LiveControlError('Combat or death present; navigation is not a combat routine')
    scene.clear.travel = travel
    assert 'Combat' in scene.clear.walk(CORRIDOR, 0)
    scene.fighting = False
    scene.clear.travel = lambda path, **k: (_ for _ in ()).throw(LiveControlError('Escape pressed'))
    with pytest.raises(LiveControlError):
        scene.clear.walk(CORRIDOR, 0)


def test_he_joins_by_the_shortest_walk_and_not_the_floor_above():
    route = (rc.Stop(Vec3(0., 20., 0.)), rc.Stop(Vec3(0., 40., 0.)), rc.Stop(Vec3(0., 2., 3.)))
    nav = NS(find_path=lambda m, a, b: [a, Vec3(0., 40., 0.), b] if b.z else [a, b])
    assert rc.join(route, nav, NS(map_id=0, position=Vec3(0., 0., 0.))) == 0


def test_a_run_has_a_turn_only_where_the_way_bends():
    line = [Vec3(float(x), 0., 0.) for x in (0, 3, 6)]
    assert rc.corners(line + [Vec3(6., 5., 0.)]) == [line[0], line[2], Vec3(6., 5., 0.)]


def test_a_patrol_that_passes_too_often_he_fetches_the_guard_from_under_its_nose(monkeypatch):
    """The landing below the shelf: one stands, one walks past it every 22 seconds."""
    loop = [(Vec3(34., 6., 0.), Vec3(34., 38., 0.)), (Vec3(34., 38., 0.), Vec3(34., 6., 0.))]
    guard = mob('guard', 42.)
    route = (rc.Stop(Vec3(0., 0., 0.)), rc.Stop(Vec3(12., 0., 0.)), rc.Stop(Vec3(24., 0., 0.), 1943, Vec3(42., 0., 0.)))
    scene = Scene(monkeypatch, [guard], route=route)
    walkable(monkeypatch, scene)
    scene.driver.guard_routes = {(0, 1942): loop}
    fought, beside = [], []
    scene.driver.on_aggro = lambda s: (fought.append(round(scene.me.x)), scene.fight(s))[1]

    def survey(state, where, probe):
        y = 6. + abs((scene.clock * 2.7) % 64. - 32.)
        patrol = Enemy('p', 1942, 'Rot Hide Savage', Vec3(34., y, 0.), 18, 'normal', 417)
        beside.append(y)                # the last look before the shot
        return state, (*scene.mobs, patrol), ()
    scene.driver.awareness.survey = survey
    monkeypatch.setattr(sight, 'no_shot', lambda m, a, b: a.distance_to(b) > 33.)
    scene.clear.let_the_patrol_pass(0)
    assert scene.shots and scene.shots[0][0] == 'guard' and fought[0] <= 2
    assert beside[-1] > 11.5        # the patrol was away from it when he shot


def test_a_line_of_sight_skips_triangles_it_cannot_touch():
    from wotlkbuddy.navigation.realm_vmap import CollisionMesh
    wall = (Vec3(5., -5., 0.), Vec3(5., 5., 0.), Vec3(5., 0., 9.))
    aside = tuple(Vec3(p.x, p.y + 12., p.z) for p in wall)
    mesh = CollisionMesh((wall, aside))
    assert list(mesh.touching((0, 1), Vec3(0., 0., 2.), Vec3(10., 0., 2.))) == [0]
    assert mesh.hit(Vec3(0., 0., 2.), Vec3(10., 0., 2.)) == pytest.approx(.5)
    assert mesh.hit(Vec3(0., 0., 2.), Vec3(4., 0., 2.)) is None


def test_after_a_fight_on_the_climb_the_shared_rest_is_skipped():
    from wotlkbuddy.questing.post_encounter import finish_encounter
    state = NS(truncated=False, player=NS(dead=False, in_combat=False))
    rested = []
    recover = lambda s: (rested.append(1), s)[1]
    finish_encounter(state, recover=recover, defend=None, driver=NS(rests_for_himself=True), log=print)
    assert not rested
    finish_encounter(state, recover=recover, defend=None, driver=NS(), log=print)
    assert rested
