"""Where a patrol will be in the next seconds, from its realm route.

Live 20261222-200459, the ground floor of Fenris Keep: he pulled one Raging
Rot Hide from a spot where the stairs were in plain view. A second one was
walking its loop on the floor above, 'another floor, not counted'. It came
down those stairs as it does every 43 seconds, turned round 7 yards from him
20 seconds after the pull, called the Savage at the foot of the stairs, and
he died to the three. The operator pulled the same enemy at level 19 from
five yards farther back, where a wall hides that whole stretch of the loop.

The route file has every waypoint in order, so the walk can be followed
forward from where the patrol is now, whichever floor that is on.
"""
from math import hypot
from time import monotonic

from wotlkbuddy.game.types import Vec3

WALK_YARDS = 2.7        # a second: his Fenris Keep recording (7 yards in 2.6 s)
FIGHT_SECONDS = 25.     # one ordinary enemy from the first cast to the last, and a breath
GAP_SECONDS = 17.       # the same without the breath, when he has just let it pass
ON_ROUTE = 2.5
SAMPLE = 2.
RISE = 4.               # the realm starts no fight with someone farther up or down


def loops(legs):
    """The entry's ordered legs, split into one closed walk per creature."""
    out = []
    for a, b in legs:
        if out and out[-1][-1][1].distance_to(a) <= 2.:
            out[-1].append((a, b))
        else:
            out.append([(a, b)])
    for walk in out:
        if walk[-1][1].distance_to(walk[0][0]) > 1.:
            walk.append((walk[-1][1], walk[0][0]))
    return out


def _along(p, a, b):
    d = (b.x - a.x, b.y - a.y, b.z - a.z)
    size = sum(v * v for v in d)
    t = 0. if not size else max(0., min(1., ((p.x-a.x)*d[0] + (p.y-a.y)*d[1] + (p.z-a.z)*d[2]) / size))
    return t, Vec3(a.x + t*d[0], a.y + t*d[1], a.z + t*d[2])


def _starts(walk, position, heading):
    """(leg, fraction) places on the loop he may be at; one there-and-back leg gives two."""
    found = []
    for i, (a, b) in enumerate(walk):
        t, q = _along(position, a, b)
        if q.distance_to(position) <= ON_ROUTE:
            found.append((i, t, (b.x - a.x) * heading[0] + (b.y - a.y) * heading[1] if heading else 1.))
    ahead = [f for f in found if f[2] > 0]
    return [(i, t) for i, t, _ in (ahead or found)]


def note_heading(driver, mob, stamp):
    """Remember which way it is walking (called with every survey)."""
    memory = getattr(driver, 'patrol_headings', None)
    if not isinstance(memory, dict):
        memory = {}
        try:
            driver.patrol_headings = memory
        except AttributeError:
            return
    last = memory.get(mob.guid)
    if last is None or not 0 <= stamp - last[0] <= 5.:
        memory[mob.guid] = (stamp, mob.position, None, stamp)
        return
    dx, dy = mob.position.x - last[1].x, mob.position.y - last[1].y
    if hypot(dx, dy) >= .7:
        memory[mob.guid] = (stamp, mob.position, (dx, dy), stamp)
    else:
        memory[mob.guid] = (*last[:3], stamp)


def note_distant(driver, map_id, mobs, stamp):
    """Patrols beyond the ordinary view, in reach of the next fight all the same.

    Twenty seconds of walking is fifty yards. In a rehearsal of the Durnholde
    yard on realm data every patrol that walked into a fight had been 51 to 64
    yards off at the pull, and he looked fifty.
    """
    from wotlkbuddy.navigation.crowd_model import load_crowd
    from wotlkbuddy.questing.encounter import Enemy
    from wotlkbuddy.questing.isolation import route_legs
    found = []
    for m in mobs:
        kind = load_crowd()[0].get(m.entry)
        if kind is None or not route_legs(driver, map_id, m.entry):
            continue
        mob = Enemy(m.guid, m.entry, '', m.position, kind.maxlevel, 'normal', 0)
        note_heading(driver, mob, stamp)
        if on_its_loop(driver, map_id, mob):
            found.append(mob)
    try:
        driver.distant_patrols = tuple(found)
    except AttributeError:
        pass


def heading_of(driver, mob):
    memory = getattr(driver, 'patrol_headings', None)
    record = memory.get(mob.guid) if isinstance(memory, dict) else None
    return record[2] if record and record[1].distance_to(mob.position) <= 4. else None


def stands_still(driver, mob):
    """Watched for eight seconds without a step: a guard of the same name on that path."""
    seen = (getattr(driver, 'camp_sightings', None) or {}).get(mob.guid)
    memory = (getattr(driver, 'patrol_headings', None) or {}).get(mob.guid)
    return bool(seen and memory and not seen[2] and memory[3] - seen[0] >= 8.)


def fight_window(driver):
    """Seconds a patrol must stay away for one fight."""
    until = getattr(driver, 'gap_open_until', None)
    return GAP_SECONDS if isinstance(until, float) and monotonic() < until else FIGHT_SECONDS


def on_its_loop(driver, map_id, mob):
    """Walking a realm route, so it will pass."""
    from wotlkbuddy.questing.isolation import route_legs
    legs = route_legs(driver, map_id, mob.entry)
    return bool(legs) and not stands_still(driver, mob) and any(
        _starts(walk, mob.position, None) for walk in loops(legs))


def second_look(driver, map_id, enemies, origin):
    """A patrol close by whose direction is not known yet: half a second tells."""
    return any(heading_of(driver, m) is None and m.position.distance_to(origin) <= 45.
               and on_its_loop(driver, map_id, m) for m in enemies)


def walk_ahead(driver, map_id, mob, within):
    """For each way this patrol may be going: its (seconds, place) from now on, SAMPLE by SAMPLE."""
    from wotlkbuddy.questing.isolation import route_legs
    legs = route_legs(driver, map_id, mob.entry)
    if not legs or stands_still(driver, mob):
        return
    heading, budget = heading_of(driver, mob), within * WALK_YARDS

    def places(walk, i, t):
        walked = 0.
        for n in range(len(walk) + 1):
            a, b = walk[(i + n) % len(walk)]
            size = a.distance_to(b)
            first = at = t * size if n == 0 else 0.
            while at <= size:
                gone = walked + at - first
                if gone > budget:
                    return
                f = at / size if size else 0.
                yield gone / WALK_YARDS, Vec3(a.x + f*(b.x-a.x), a.y + f*(b.y-a.y), a.z + f*(b.z-a.z))
                at += SAMPLE
            walked += size - first

    for walk in loops(legs):
        for i, t in _starts(walk, mob.position, heading):
            yield places(walk, i, t)


def coming(driver, map_id, mob, spot, reach, *, within=FIGHT_SECONDS):
    """(seconds, place) when this patrol next stands in sight of `spot` inside `reach`, or None."""
    from wotlkbuddy.questing.sight import walled
    seen = (next(((seconds, p) for seconds, p in places
                  if abs(p.z - spot.z) <= RISE and p.distance_to(spot) <= reach and not walled(map_id, p, spot)),
                 None) for places in walk_ahead(driver, map_id, mob, within))
    return min((s for s in seen if s), key=lambda s: s[0], default=None)
