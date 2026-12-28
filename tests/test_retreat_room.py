"""Getting off a rooted enemy in a tight place (live 20261222-170712, Fenris Keep).

He rooted a Raging Rot Hide with a wall at his back, 'skipped' the retreat and
died beside it. The floor to his left was open.
"""
from math import hypot, pi
from types import SimpleNamespace as NS

from wotlkbuddy.combat import mage_tactics, retreat_room
from wotlkbuddy.combat.retreat_room import escape
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES
from wotlkbuddy.questing import isolation, patrol_hold

HERE = Vec3(0., 0., 61.)
KEYS = {v: k for k, v in _MOVEMENT_SCANCODES.items()}


def mob(guid, x, y, z=61., entry=1943, level=19):
    return NS(guid=guid, entry=entry, position=Vec3(x, y, z), health=400, level=level,
              classification='normal', name='Raging Rot Hide')


def room(x0, x1, y0, y1):
    """Clear floor inside a rectangle; he faces +x, so left is +y."""
    return lambda a, b: x0 <= b.x <= x1 and y0 <= b.y <= y1


def look(clear, *mobs, spacing=6.):
    target = mob('T', 3., 0.)
    return escape(NS(position=HERE, facing_rad=0., map_id=None), target.position, (target, *mobs),
                  clear, spacing, rooted_radius=8.)


def test_a_wall_behind_means_sideways():
    way = look(room(-1., 4., -1., 12.))
    assert way.key == 'strafe-left' and way.turn == 0. and way.separation >= 6.


def test_a_short_sidestep_counts_when_a_long_one_does_not_fit():
    way = look(room(-1., 4., -5.5, 1.))
    assert way.key == 'strafe-right' and way.length <= 5.5 and way.separation > 5.


def test_he_turns_when_only_a_diagonal_is_open():
    # Clear floor only along the diagonal behind him to the left.
    diagonal = lambda a, b: abs(b.x + b.y) < .8 and b.x <= 0.
    way = look(diagonal)
    assert way.turn and way.point.x < -1. and way.point.y > 1.


def test_out_of_a_dead_end_he_goes_past_the_rooted_enemy():
    way = look(room(-1., 14., -1., 1.))
    assert way.key == 'forward' and way.point.x >= 9. and way.separation >= 6.


def test_he_does_not_back_into_another_enemy():
    fresh_one = mob('N', -11., 0.)
    way = look(room(-12., 4., -1., 12.), fresh_one)
    assert hypot(way.point.x + 11., way.point.y) >= 7.
    assert look(room(-1., 1., -1., 1.)) is None      # nowhere to go at all


def test_mobs_on_other_floors_do_not_close_the_way(monkeypatch):
    above = mob('A', -5., 0., z=70.)
    assert not retreat_room.in_play(None, above, HERE)
    level = mob('B', -5., 0.)
    assert retreat_room.in_play(None, level, HERE)
    from wotlkbuddy.questing import sight
    monkeypatch.setattr(sight, 'walled', lambda *a: True)
    assert not retreat_room.in_play(0, level, HERE)


class Tight:
    """Him, a rooted enemy in front and a wall behind; keys move and turn him for real."""

    def __init__(self, clear, others=()):
        self.x = self.y = self.facing = 0.
        self.pressed, self.key, self.others = [], None, others
        self.driver = NS(combat_position=self.where, direct_path_clear=clear, keyboard=self,
                         awareness=NS(survey=lambda s, w, probe=False: (s, (mob('T', 3., 0.), *others), ())),
                         emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)

    def where(self, state=None):
        return NS(position=Vec3(self.x, self.y, 61.), x=self.x, y=self.y, z=61., map_id=0,
                  facing_rad=self.facing)

    def state(self, *_):
        return NS(truncated=False, target_auras=('Frost Nova',),
                  player=NS(guid='me', target_guid='T', dead=False, in_combat=True, health=345, max_health=367),
                  combat_target=NS(entry_id=1943, dead=False, attackable=True, health=340, max_health=449))

    def key_down(self, scan):
        self.key = KEYS[scan]
        self.pressed.append(self.key)

    def key_up(self, scan):
        self.key = None

    def sleep(self, seconds):
        from math import cos, sin
        side = {'forward': 0., 'backward': pi, 'strafe-left': pi / 2, 'strafe-right': -pi / 2}
        if self.key in side:
            speed = 4.5 if self.key == 'backward' else 7.
            self.x += speed * seconds * cos(self.facing + side[self.key])
            self.y += speed * seconds * sin(self.facing + side[self.key])
        elif self.key:
            self.facing += (1 if self.key == 'turn-left' else -1) * 3. * seconds

    def retreat(self):
        logs = []
        mage_tactics.finish_rooted_retreat(self.state(), driver=self.driver, fresh=self.state,
                                           log=logs.append, sleep=self.sleep, now=lambda: 0.)
        return logs, hypot(self.x - 3., self.y)


def test_after_the_nova_he_sidesteps_left_with_a_wall_behind():
    him = Tight(room(-1., 4., -1., 12.), others=(mob('up', -4., 2., z=70.), mob('down', 0., 6., z=52.)))
    logs, gap = him.retreat()
    assert set(him.pressed) == {'strafe-left'} and gap >= 6. and not any('skipped' in line for line in logs)


def test_after_the_nova_he_turns_and_leaves_when_no_plain_step_fits(monkeypatch):
    from wotlkbuddy.live import face_point
    monkeypatch.setattr(face_point, '_TURN_CALIBRATIONS', {})
    him = Tight(lambda a, b: abs(b.x + b.y) < 1.2 and b.x <= 0.)
    logs, gap = him.retreat()
    assert him.pressed[0].startswith('turn') and gap >= 5.5
    assert any('no room straight back' in line for line in logs)


def test_the_nova_is_cast_in_a_corner_with_a_way_out():
    him = Tight(lambda a, b: abs(b.x + b.y) < 1.2 and b.x <= 0.)
    hurt = him.state()
    hurt.player.health = 200
    assert mage_tactics.nova_geometry(hurt, him.driver)
    him.driver.direct_path_clear = lambda a, b: False
    assert mage_tactics.nova_geometry(hurt, him.driver) is None


def walk(d, *points):
    for p in points:
        isolation.note_trail(d, 0, Vec3(*p, 61.))


def test_he_falls_back_over_his_own_steps_to_rest():
    d = NS(camp_sightings={})
    walk(d, *((x, 0.) for x in range(0, 31, 3)))
    front = Vec3(30., 0., 61.)
    path = isolation.quiet_trail(d, 0, front, [mob('g', 42., 0.)], lambda m: 22.)
    assert path[0] == front and path[-1].x == 18.
    assert isolation.quiet_trail(d, 0, front, [mob('g', 15., 0.)], lambda m: 40.) is None
    walk(d, (18., 0.))                     # back there: the way to the front is forgotten
    assert d.trail[-1][1].x == 18.
    walk(d, (500., 0.))                    # a hearthstone is not a walk
    assert len(d.trail) == 1


def test_a_patrol_in_range_and_in_sight_is_pulled_at_once(monkeypatch):
    """He watched one 18 yards off until it walked into him."""
    patrol = mob('p', 18., 0.)
    monkeypatch.setattr(patrol_hold, 'patrols_in_the_way', lambda *a: [patrol])
    d = NS(guard_routes={}, active_quest_entries=(), camp_sightings={})
    d.awareness = NS(survey=lambda s, w, probe=False: (s, (patrol,), ()))
    waits, logs = [], []
    s = NS(player=NS(level=20, health=367, max_health=367, in_combat=False, dead=False, guid='me'),
           resources=NS(mana=1160, max_mana=1231))
    patrol_hold.hold_for_patrol(s, driver=d, player_position=NS(position=HERE, map_id=0),
                                path_ahead=[Vec3(10., 0., 61.)], log=logs.append,
                                fresh=lambda st, delay=.1: waits.append(delay) or st)
    assert not waits and 'pulling it now' in logs[-1]
    assert isolation.current_choice(d) == 'p'


def test_out_of_a_corner_he_runs_round_the_bend(monkeypatch):
    """Live 20261228-221810, beside Piznik: rock on three sides, two yards gained after the Nova, dead."""
    from wotlkbuddy.live import face_point
    monkeypatch.setattr(face_point, '_TURN_CALIBRATIONS', {})
    him = Tight(lambda a, b: False)
    bend = [Vec3(0., 0., 61.), Vec3(0., 9., 61.), Vec3(-9., 14., 61.)]
    him.driver.combat_way = lambda a, b: bend
    turned = []
    him.driver.face_combat_target = lambda s: turned.append(him.x) or s
    logs, gap = him.retreat()
    assert turned and turned[-1] < -8.              # and turns round to them there
    assert gap >= retreat_room.ROOM and any('running' in line for line in logs)
    him = Tight(lambda a, b: False)
    him.driver.combat_way = lambda a, b: []
    logs, gap = him.retreat()
    assert gap < 4. and any('skipped' in line for line in logs)


def test_the_run_ends_away_from_all_of_them_and_from_everybody_else():
    rooted = [Vec3(3., 0., 0.), Vec3(3., 3., 0.)]
    straight = lambda a, b: [a, b]
    origin = Vec3(0., 0., 0.)
    way = retreat_room.way_along(origin, rooted, [], straight)
    assert min(way[-1].distance_to(p) for p in rooted) >= retreat_room.ROOM
    idle = Vec3(-14., 0., 0.)
    way = retreat_room.way_along(origin, rooted, [idle], straight)
    assert way[-1].distance_to(idle) >= retreat_room.NEW_ENEMY
    assert retreat_room.way_along(origin, rooted, [], lambda a, b: [a, Vec3(30., 30., 0.), b]) is None    # too long a way


def test_while_he_guards_somebody_he_runs_to_the_place_he_shoots_from():
    rooted, origin, post = [Vec3(3., 0., 0.)], Vec3(0., 0., 0.), Vec3(20., 3., 0.)
    straight = lambda a, b: [a, b]
    assert retreat_room.way_along(origin, rooted, [], straight, post)[-1] == post
    assert retreat_room.way_along(origin, rooted, [], straight, Vec3(5., 0., 0.))[-1].distance_to(rooted[0]) >= retreat_room.ROOM
