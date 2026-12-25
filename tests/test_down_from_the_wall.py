"""Live 20261225-174857: two deaths on the way to the last prisoner, and what each one showed."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from test_cave_quest import Ledge
from test_recorded_clear import Scene, no_walls  # noqa: F401

from wotlkbuddy.combat import crowd_control as cc, retreat_room
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import recorded_clear as rc
from wotlkbuddy.questing.encounter import Enemy

DRULL = Vec3(-485.26, -1343.86, 53.65)      # his chain, as the quest profile has it


def test_the_way_to_drull_goes_along_the_wall_and_down():
    route = rc.route_to(0, DRULL)
    clear = rc.Clear(route, driver=NS(), nav=None, travel=None, sample=None, sleep=None, log=None)
    jump = [i for i, s in enumerate(route) if clear.in_the_hole(s.point)]
    assert len(jump) == 1
    top, grass = route[jump[0]].point, route[jump[0] + 1].point
    assert route.out[-2:] == (top, grass)
    assert 11. < top.z - grass.z < 12.9     # with the jump under the 14.5 yards a fall is free
    gaps = [a.point.distance_to(b.point) for a, b in zip(route, route[1:])]
    assert max(g for i, g in enumerate(gaps) if i != jump[0]) < 6.3
    assert clear.leg(jump[0] - 3, route[jump[0] - 3].point, 0)[0] == jump[0]    # he stops there and jumps
    assert all(s.point.distance_to(s.target) <= rc.SHOT_YARDS for s in route if s.target)


def test_the_run_is_as_long_as_the_jump_is_wide_not_as_deep(monkeypatch):
    route = rc.route_to(0, DRULL)
    top, grass = route.out[-2:]
    game = Ledge(top, top.x)
    game.edge = 1e9
    monkeypatch.setattr('wotlkbuddy.live.face_point.face_point', lambda p, **k: setattr(game, 'aim', p))
    driver = NS(keyboard=game, combat_position=None, emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    rc.Clear(route, driver=driver, nav=None, travel=None, sleep=game.sleep, log=lambda m: None,
             sample=lambda: (NS(sequence=1, player=NS(in_combat=False)), NS(position=game.me, map_id=0))).jump_to(grass)
    assert game.jumped
    assert 12. < game.me.distance_to(top) < 14.5     # yards run; 17.5 took him on into the next guard


def frame(target='add', cast=0, auras=(), combat=True):
    return NS(player=NS(target_guid=target, in_combat=combat, dead=False), current_cast_remaining_ms=cast,
              target_auras=auras)


@pytest.mark.parametrize('casting, seen', [(15, True), (45, True)])
def test_a_sheep_pushed_back_by_hits_is_still_seen_to_land(casting, seen):
    frames = iter([frame(cast=900)]*casting+[frame()]*3+[frame(auras=('Polymorph',))]*200)
    landed = any('Polymorph' in s.target_auras for s in cc.while_it_lands(frame(), lambda *_: next(frames)))
    assert landed is seen


def test_a_sheep_that_never_lands_is_not_waited_for_long():
    assert len(list(cc.while_it_lands(frame(), lambda *_: frame()))) == 20
    frames = iter([frame(cast=900)]*8+[frame()]*200)
    assert len(list(cc.while_it_lands(frame(), lambda *_: next(frames)))) == 18


def test_after_the_sheep_he_is_back_on_the_wounded_one_and_not_on_its_namesake():
    said = []

    def fresh(state, *_):
        return frame('wounded' if said[-1] == '/targetlasttarget' else 'namesake')
    driver = NS(chat=said.append, target_objective_name=Mock(return_value=True))
    state = cc.back_to(frame('add'), NS(guid='wounded', name='Syndicate Watchman', entry=2261),
                       driver=driver, fresh=fresh)
    assert state.player.target_guid == 'wounded' and said == ['/targetlasttarget']
    driver.target_objective_name.assert_not_called()


def test_walled_in_he_does_not_measure_every_length_of_every_way(monkeypatch):
    monkeypatch.setattr(retreat_room, 'in_play', lambda *a: True)
    where = NS(position=Vec3(0., 0., 0.), facing_rad=0., map_id=0)
    asked = []
    look = lambda clear: retreat_room.escape(where, Vec3(2., 0., 0.), (), clear, 6., rooted_radius=8.)
    assert look(lambda a, b: asked.append(b)) is None
    assert len(asked) < 100     # of 192
    clock = iter(i*.3 for i in range(99))
    monkeypatch.setattr(retreat_room, 'monotonic', lambda: next(clock))
    asked.clear()
    assert look(lambda a, b: asked.append(b)) is None and len(asked) == 2     # half a second, then he casts


def test_a_long_stand_without_a_cast_names_what_took_the_time(monkeypatch):
    """13 seconds beside a Rogue, and the log said nothing: gaps over four seconds were left out."""
    from wotlkbuddy.questing import defense
    state, said = NS(player=NS(guid='me')), []
    monkeypatch.setattr(defense, '_cast_ended', {'me': 0.})
    monkeypatch.setattr(defense, '_beat_steps', {'Frost Nova check': 12.6})
    defense.note_cast_pace(state, NS(name='Fire Blast'), said.append, now=lambda: 13.3)
    assert 'Frost Nova check 12.6s' in said[0]
    monkeypatch.setattr(defense, '_beat_steps', {'facing': .3})
    defense.note_cast_pace(state, NS(name='Fire Blast'), said.append, now=lambda: 13.3)
    assert len(said) == 1       # that was the walk to the next fight


def test_the_whole_way_one_guard_at_a_time(monkeypatch):
    route = rc.route_to(0, DRULL)
    guards = [Enemy(name, entry, 'Syndicate', Vec3(*at), 21, 'normal', 500) for name, entry, at in (
        ('on the wall', 2261, (-539.8, -1356.7, 64.8)), ('at the door', 2261, (-497.5, -1340.7, 53.5)),
        ('Jailor Eston', 2427, (-489.3, -1341.9, 53.6)))]
    scene, jumps = Scene(monkeypatch, guards, route=route), []
    scene.me = route[0].point

    def climb(self, here):
        jumps.append([m.guid for m in scene.mobs])
        scene.me = route.out[-1]
    monkeypatch.setattr(rc.Clear, 'climb_out', climb)
    world = NS(map_id=0, position=scene.me)
    assert rc.clear_the_way(world, DRULL, driver=scene.driver, nav=scene.clear.nav, travel=scene.travel,
                            sample=scene.sample, sleep=scene.wait, log=lambda m: None, now=lambda: scene.clock)
    assert len(jumps) == 1 and scene.me.distance_to(DRULL) < 5.
    assert scene.shots[0][0] == 'on the wall' and len(scene.shots) == 3 and not scene.mobs
