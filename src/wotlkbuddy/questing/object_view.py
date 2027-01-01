"""Stand where a small quest object can be seen and clicked.

Live 20261219-073708 (Pyrewood, Arugal's Folly): the Dusty Spellbooks were
hovered and clicked from 3.7 yards with no credit (out of reach, as with the
Deathknell boxes), and the closer approach left him 1.6 yards away. There the
book sat under his own character: 43 cycles of 14-second hover probes never
saw it again. Later the one approach point, 2.5 yards from the book toward
him, lay inside the table and the route was 'blocked by navmesh geometry'.
So: approach from whichever side the floor allows, and when he stands on top
of the object, step back until it is in view again (still within reach).
"""
from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, hypot, sin, radians

from wotlkbuddy.game.types import Vec3

STAGING_YARDS = 2.5       # where an approach ends: inside the reach that credited the Deathknell boxes
VIEW_YARDS = 2.6          # stepped back to when he stands on top of it
TOO_CLOSE_YARDS = 2.2     # nearer than this his own model can hide a small object
BACKPEDAL_SPEED = 4.5
ANGLES = (0, 45, -45, 90, -90, 135, -135, 180)


@dataclass(frozen=True, slots=True)
class Beside(Vec3):
    """A place to stand at an object, not the object itself."""


def staging_points(target, origin, radius=STAGING_YARDS):
    """Points ``radius`` from the object, the side facing him first."""
    base = atan2(origin.y - target.y, origin.x - target.x)
    for degrees in ANGLES:
        a = base + radians(degrees)
        yield Beside(target.x + cos(a) * radius, target.y + sin(a) * radius, target.z)


def too_close_to_see(target, where):
    return hypot(target.x - where.x, target.y - where.y) < TOO_CLOSE_YARDS


def step_back_for_view(state, target, *, driver, nav, map_id, world_position, fresh, sleep, log):
    """Backpedal (still facing it) to about VIEW_YARDS from the object.

    Returns (state, moved). Only when the floor behind him is clear on the
    navmesh; a backward step keeps him facing the object he just turned to.
    """
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    _, where = world_position(state)
    xy = hypot(target.x - where.x, target.y - where.y)
    if not too_close_to_see(target, where):
        return state, False
    need = VIEW_YARDS - xy
    ux, uy = ((where.x - target.x) / xy, (where.y - target.y) / xy) if xy > .1 else (1., 0.)
    behind = Vec3(where.x + ux * need, where.y + uy * need, where.z)
    check = getattr(nav, 'segment_clear', None)
    try:
        clear = callable(check) and bool(check(map_id, where.position, behind))
    except (OSError, ValueError, RuntimeError):
        clear = False
    if not clear:
        log(f'Object view: {xy:.1f}y from it and the floor behind is blocked; not stepping back')
        return state, False
    backward_pulse(driver, sleep, min(1.2, need / BACKPEDAL_SPEED + .1))
    state = fresh(state)
    _, after = world_position(state)
    now_xy = hypot(target.x - after.x, target.y - after.y)
    log(f'Object view: stepped back {xy:.1f}->{now_xy:.1f}y so the object is not hidden under him')
    return state, now_xy > xy + .3
