"""The operator 20261222: 'I was very careful to isolate every enemy possible.'

Live 20261222-200459, the ground floor of Fenris Keep. The room is reduced to
what killed him: one Raging Rot Hide to pull, a second on its loop upstairs,
the Savage at the foot of its stairs, and a wall he could have fought behind.
"""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import crowd_control, mob_roles
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import isolation, patrol_walk, safe_rest, sight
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
