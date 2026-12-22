"""The operator 20261222: 'I was very careful to isolate every enemy possible.'

Live 20261222-200459, the ground floor of Fenris Keep. The room is reduced to
what killed him: one Raging Rot Hide to pull, a second on its loop upstairs,
the Savage at the foot of its stairs, and a wall he could have fought behind.
"""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import crowd_control, mob_roles
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import choose_ground, isolation, patrol_walk, safe_rest, sight
from wotlkbuddy.questing.encounter import Enemy

PLAYER = NS(level=21, health=382, max_health=382, in_combat=False, dead=False, guid='me')
OPEN, BEHIND = Vec3(0., 0., 60.), Vec3(0., 8., 60.)
UP, STAIRS, FOOT, TURN = Vec3(20., -30., 69.), Vec3(20., -10., 69.), Vec3(20., 0., 60.), Vec3(8., 0., 60.)
LOOP = [(UP, STAIRS), (STAIRS, FOOT), (FOOT, TURN), (TURN, FOOT), (FOOT, STAIRS), (STAIRS, UP)]


def mob(guid, x, y, z=60., level=18, entry=1943):
    return Enemy(guid, entry, f'Rot Hide {guid}', Vec3(x, y, z), level, 'normal', 417)


TARGET, SAVAGE = mob('target', 0., -22.), mob('savage', 20., 8., entry=1942, level=19)


@pytest.fixture(autouse=True)
def room(monkeypatch):
    """A wall along y = 4 from x = 4 on: from BEHIND the foot of the stairs is hidden."""
    def clear(map_id, a, b):
        if (a.y - 4.) * (b.y - 4.) >= 0:
            return True
        t = (4. - a.y) / (b.y - a.y)
        return a.x + t * (b.x - a.x) < 3.
    sight._sight.cache_clear(); sight._shot.cache_clear()
    monkeypatch.setattr(sight, 'wall_atlas', lambda: NS(clear=clear))
    yield
    sight._sight.cache_clear(); sight._shot.cache_clear()


def driver(**kw):
    trail = [(0, Vec3(0., y, 60.)) for y in (12., 10., 8., 6., 4., 2., 0.)]
    return NS(**{**dict(guard_routes={(0, 1943): LOOP}, stationary_guards=set(), trail=trail), **kw})


def count(patrol, spot, drv=None):
    return isolation.forecast(TARGET, (TARGET, SAVAGE, patrol), spot, player=PLAYER, driver=drv or driver(), map_id=0)


def test_a_patrol_upstairs_that_will_walk_past_counts_and_brings_the_one_it_passes():
    patrol = mob('patrol', 20., -30., 69.)
    f = count(patrol, OPEN)
    assert [m.guid for m in f.joiners] == ['patrol']
    assert 'walks past' in f.reasons[0]
    near = mob('savage', 14., 3., entry=1942, level=16)       # beside the place where it sees him
    f = isolation.forecast(TARGET, (TARGET, near, patrol), Vec3(-6., 0., 60.), player=PLAYER, driver=driver(), map_id=0)
    assert {m.guid for m in f.joiners} == {'patrol', 'savage'}


def test_behind_the_wall_he_fights_one():
    assert count(mob('patrol', 20., -30., 69.), BEHIND).count == 1


def test_the_walk_is_followed_the_way_it_is_going():
    drv = driver()
    down, up = mob('patrol', 20., -20., 69.), mob('patrol', 20., -24., 69.)
    patrol_walk.note_heading(drv, down, 10.)
    patrol_walk.note_heading(drv, up, 11.)           # going up: a whole lap before it is back
    away = patrol_walk.coming(drv, 0, up, OPEN, 16., within=60.)
    patrol_walk.note_heading(drv, down, 12.)         # turned: coming down
    soon = patrol_walk.coming(drv, 0, down, OPEN, 16., within=60.)
    assert soon[0] < away[0]
    assert patrol_walk.coming(drv, 0, up, OPEN, 16., within=1.) is None


def test_a_guard_with_the_same_name_standing_on_the_path_is_no_patrol():
    drv, guard = driver(), mob('guard', 20., -20., 69.)
    for stamp in range(0, 10):
        isolation.note_positions(drv, [guard], now=lambda s=stamp: float(s))
    assert not patrol_walk.on_its_loop(drv, 0, guard)
    assert patrol_walk.coming(drv, 0, guard, OPEN, 16.) is None


class Room:
    """He, the patrol walking its loop, and a clock."""

    def __init__(self, start):
        self.clock, self.me, self.start, self.logs, self.walks = 0., OPEN, start, [], []
        self.drv = driver(walk_ground=self.walk, rest_location=lambda: (self.state, self.where()))
        self.drv.awareness = NS(survey=lambda s, w, probe=False: (s, self.enemies(), ()))
        self.state = NS(player=PLAYER)

    def where(self):
        return NS(position=self.me, map_id=0)

    def patrol(self):
        left = (self.start + self.clock * patrol_walk.WALK_YARDS) % sum(a.distance_to(b) for a, b in LOOP)
        for a, b in LOOP:
            size = a.distance_to(b)
            if left <= size:
                f = left / size
                return mob('patrol', a.x+f*(b.x-a.x), a.y+f*(b.y-a.y), a.z+f*(b.z-a.z))
            left -= size

    def enemies(self):
        return (TARGET, SAVAGE, self.patrol())

    def walk(self, path):
        self.walks.append(path[-1])
        self.me = path[-1]
        self.clock += 2.

    def fresh(self, state, delay=.1):
        self.clock += delay
        return state

    def go(self, wanted):
        isolation.note_positions(self.drv, self.enemies(), now=lambda: self.clock)
        self.clock += .5
        isolation.note_positions(self.drv, self.enemies(), now=lambda: self.clock)
        return choose_ground.one_at_a_time(self.state, driver=self.drv, wanted=wanted, enemies=self.enemies(),
                                           origin=self.me, map_id=0, fresh=self.fresh, log=self.logs.append,
                                           now=lambda: self.clock)


def test_he_goes_back_to_where_it_comes_alone():
    r = Room(0.)
    with pytest.raises(LiveControlError, match='fresh Detour replan'):
        r.go((TARGET,))
    assert r.walks[0].y > 4 and 'comes alone' in r.logs[0]
    f = isolation.forecast(TARGET, r.enemies(), r.me, player=PLAYER, driver=r.drv, map_id=0)
    assert f.count == 1
    for _ in range(2):      # not back and forth for the same enemy: once back, once waiting, then the old rules
        r.me = OPEN
        r.clock += 5.
        before = len(r.walks)
        try:
            r.go((TARGET,))
        except LiveControlError:
            assert 'comes alone' not in r.logs[-1] or 'now' in r.logs[-1]
    assert len(r.walks) == before


def test_he_lets_the_patrol_pass_out_of_its_sight_and_pulls_in_the_gap(monkeypatch):
    r = Room(0.)
    monkeypatch.setattr(choose_ground, 'alone_from', lambda *a, **k: None)
    monkeypatch.setattr(choose_ground, 'monotonic', lambda: r.clock)
    monkeypatch.setattr(patrol_walk, 'monotonic', lambda: r.clock)
    monkeypatch.setitem(isolation.note_positions.__kwdefaults__, 'now', lambda: r.clock)
    with pytest.raises(LiveControlError, match='fresh Detour replan'):
        r.go((TARGET,))
    assert [w.y > 4 for w in r.walks] == [True, False] and r.me == OPEN
    assert 'has gone by' in r.logs[-1]
    isolation.note_positions(r.drv, r.enemies(), now=lambda: r.clock)
    f = isolation.forecast(TARGET, r.enemies(), OPEN, player=PLAYER, driver=r.drv, map_id=0)
    assert f.count == 1


def test_without_better_ground_nothing_changes():
    r = Room(0.)
    r.drv.trail = []
    assert r.go((TARGET,)) is r.state and not r.walks


def test_he_does_not_sit_down_in_the_path_of_a_patrol():
    patrol = mob('patrol', 20., -20., 69.)
    assert safe_rest.patrol_due(driver(), NS(position=OPEN, map_id=0), patrol, PLAYER)
    assert not safe_rest.patrol_due(driver(), NS(position=BEHIND, map_id=0), patrol, PLAYER)


def test_an_undead_is_known_before_he_targets_it():
    assert mob_roles.creature_type(1942) == 'Undead' and mob_roles.creature_type(1538) == 'Humanoid'
    rules = (NS(creature_types=frozenset({'Beast', 'Humanoid', 'Critter'})),)
    nobody = NS(combat_target=None)
    assert not crowd_control.control_candidate(nobody, SAVAGE, rules)
    assert crowd_control.control_candidate(nobody, mob('friar', 0., 0., entry=1538), rules)


def test_three_weak_ones_are_not_walked_into():
    from wotlkbuddy.questing.patrol_hold import weak
    brutes = [mob(str(n), 10. * n, 10., level=16, entry=1943) for n in range(3)]
    assert weak(PLAYER, brutes[:2]) and not weak(PLAYER, brutes)
