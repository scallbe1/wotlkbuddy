"""Hunt the ones that stand alone first.

Live 20261227-172153, Between a Rock and a Thistlefur: 12 Avengers and 12 Shamans,
most of whose spawns have at most one other near them. He went into the one knot of
the camp, pulled two and three at once and died twice. The operator: 'you have
full world awareness ... it is not necessary to attack an entire camp with
linked pulls to complete this quest'.

The realm's spawns and patrol routes say who stands beside each spawn. While one
with little company is left within reach, those in a crowd are not hunted.
"""
from math import hypot
from time import monotonic
from types import SimpleNamespace

from wotlkbuddy.questing.death_summons import in_earshot, out_of_sight

HELPER_YARDS = 20.      # its own kind: they answer the call, or wander up to it
STRANGER_YARDS = 15.    # anyone else hostile: notices him, but does not come for its sake
STRONG_YARDS = 45.      # an enemy too strong for him, and room to back off in
STRONG_FLOOR = 20.      # and it looks down on him from a ledge or a tower's first floor
LOOP_YARDS = 25.        # a patrol's route
AT_HOME_YARDS = 6.      # past its own circle and still the creature of that spawn
SEEN_YARDS = 35.        # this near he sees whether anyone stands there
REACH_YARDS = 360.      # the hunt's own search radius
TOO_STRONG = 10         # one of those counts as a crowd: no spot beside it while another is left
INDOORS = 2             # others that standing in a house or a mine counts for, when some stand outside
OUT_OF_SIGHT = 2        # and standing where he would not see whom its death brings
FEW = 1                 # neighbours within those reaches that he times his pull around
APART_YARDS = 40.       # walked for each neighbour less
LOOK_AT = 12            # places whose way he looks up at a time
WAY_CELL = 10.          # yards he moves before he looks again
THERE_YARDS = 6.
EMPTY_SECONDS = 300.    # then it may have come back


def company(crowd, entry, place, *, legs=None):
    """How many others belong to this spawn's fight; 0 when it stands alone."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.navigation.assist import helps
    from wotlkbuddy.navigation.crowd_model import gray_level
    from wotlkbuddy.questing.isolation import leg_point
    others = 0
    for other, x, y, z in crowd.near(place, STRONG_YARDS):
        gap, kind = hypot(x-place.x, y-place.y), crowd.templates.get(other)
        if kind is None or not crowd.hostile(kind) or other == entry and gap < .5:
            continue
        strong = kind.rank or kind.maxlevel > crowd.level+2
        if abs(z-place.z) > (STRONG_FLOOR if strong else 10):
            continue
        reach = STRONG_YARDS if strong else HELPER_YARDS if helps(other, entry) else STRANGER_YARDS
        if gap <= reach and (strong or helps(other, entry) or kind.maxlevel > gray_level(crowd.level)):
            others += TOO_STRONG if strong else 1
    for (map_id, other), route in (legs or {}).items():
        kind = crowd.templates.get(other)
        if map_id != crowd.map_id or kind is None or not crowd.hostile(kind) or kind.maxlevel <= gray_level(crowd.level):
            continue
        near = (leg_point(place, Vec3(*_xyz(a)), Vec3(*_xyz(b))) for a, b in route)
        if any(hypot(p.x-place.x, p.y-place.y) <= LOOP_YARDS and abs(p.z-place.z) <= 10 for p in near):
            others += 1
    return others


def _xyz(p):
    return p.x, p.y, p.z


class Loners:
    """The lone spawns of what he hunts now, and which of them he found empty."""

    def __init__(self, driver, spawns, entries, routes, *, nav=None, now=monotonic):
        self.nav, self.ways = nav, {}
        self.driver, self.spawns, self.entries, self.routes, self.now = driver, spawns, tuple(entries), routes, now
        self.empty = getattr(driver, 'lone_spawns_empty', None)
        if not isinstance(self.empty, dict):
            self.empty = driver.lone_spawns_empty = {}
        self.known, self.where = {}, None

    def company(self, state, map_id, entry, place):
        key = map_id, entry, round(place.x), round(place.y), state.player.level
        if key not in self.known:
            self.known[key] = company(self.crowd(state, map_id), entry, place,
                                      legs=getattr(self.driver, 'guard_routes', None)) + self.indoors(map_id, place)
            # Live 20270101-211802: 20 Kolkars for Verog the Dervish, all of them out of sight of his tent.
            self.known[key] += OUT_OF_SIGHT if out_of_sight(self.entries, place) else 0
        return self.known[key]

    def indoors(self, map_id, place):
        """Those outside first. Live 20270101-202856: 19 of the 51 Venture Co. with the Cats Eye Emerald (5 in 100, a
        new one every five minutes) stand in the open; he was killed by three in a house."""
        from wotlkbuddy.questing.sight import roofed
        return INDOORS if roofed(map_id, place) and any(
            not roofed(map_id, s.position) for s in self.sites(SimpleNamespace(map_id=map_id, position=place))) else 0

    def crowd(self, state, map_id):
        key = map_id, state.player.level
        if key not in self.known:
            from wotlkbuddy.live.world_position import observed_race_token
            from wotlkbuddy.navigation.crowd_model import Crowd
            self.known[key] = Crowd(map_id, state.player.level, observed_race_token(state))
        return self.known[key]

    def way(self, state, where, place):
        """Yards on foot, or None when it does not get there or leads past one far too strong for him.

        Live 20261227-234220: from the ledge below the Sentinels to the Sister 73 yards
        on, past them, over and over; others were a clear walk away. Live 20261231-174856, Drygulch
        Ravine: a harpy on a ledge 15 yards up counted as 16 yards off, and every few steps the search
        for a lift or a jump up to another one took 25 seconds.
        """
        from wotlkbuddy.navigation.proxy import near_way
        from wotlkbuddy.navigation.route_planner import length, samples
        at = where.position
        key = where.map_id, round(at.x/WAY_CELL), round(at.y/WAY_CELL), round(place.x), round(place.y), round(place.z)
        if key not in self.ways:
            path = near_way(self.nav)(where.map_id, at, place)
            there = (bool(path) and hypot(path[-1].x-place.x, path[-1].y-place.y) <= THERE_YARDS
                     and place.z-path[-1].z <= THERE_YARDS)       # not the foot of the cliff it stands on
            crowd = self.crowd(state, where.map_id)
            past = there and any(crowd.templates[s[0]].maxlevel > crowd.level+2
                                 for s in crowd.fights([p for p, _ in samples(path)]))
            self.ways[key] = length(path) if there and not past else None
        return self.ways[key]

    def clear_sites(self, state, where):
        """{spawn: yards on foot} of the nearest worth a visit with a clear way; empty without a navmesh."""
        if self.nav is None:
            return {}
        left, most = self.left(state, where), self.fewest(state, where)
        near = sorted((s for s, n in left.items() if n <= most), key=lambda s: s.position.distance_to(where.position))
        ways = ((s, self.way(state, where, s.position)) for s in near[:LOOK_AT])
        return {_key(s): yards for s, yards in ways if yards is not None}

    def note(self, where, living):
        """Which of the spawns close by have nobody at home."""
        self.where = where
        for spawn in self.sites(where):
            if spawn.position.distance_to(where.position) <= SEEN_YARDS and not any(
                    m.entry == spawn.entry and self.at_home(where.map_id, m, spawn) for m in living):
                self.empty[_key(spawn)] = self.now()

    @staticmethod
    def at_home(map_id, mob, spawn):
        from wotlkbuddy.navigation.haunts import haunt
        home = haunt(map_id, mob.entry, mob.position)
        gap = hypot(home[0]-spawn.x, home[1]-spawn.y) if home else mob.position.distance_to(spawn.position)
        return gap <= AT_HOME_YARDS

    def sites(self, where):
        found = (s for entry in self.entries for s in self.spawns.find(entry, where.map_id, 100))
        return in_earshot(self.entries, [s for s in found if s.position.distance_to(where.position) <= REACH_YARDS])

    def left(self, state, where):
        """{spawn: how many stand with it} for those worth a visit: not seen empty, not out of reach."""
        return {s: self.company(state, where.map_id, s.entry, s.position) for s in self.sites(where)
                if self.now()-self.empty.get(_key(s), -1e9) >= EMPTY_SECONDS
                and self.routes.recently_visited.get(_key(s)[1:], 0) < 2
                and _key(s)[1:] not in self.routes.failed_navigation}

    def fewest(self, state, where):
        """How much company he puts up with now: one neighbour at a distance, or the least there is."""
        return max(FEW, min(self.left(state, where).values(), default=99))

    def around(self, state, where, mob, living):
        """How many stand with this one: where it belongs, or where it is when it belongs nowhere."""
        from wotlkbuddy.game.types import Vec3
        from wotlkbuddy.navigation.haunts import haunt
        from wotlkbuddy.questing.live_hunt_density import nearby_threat_count
        home = haunt(where.map_id, mob.entry, mob.position)
        return (self.company(state, where.map_id, mob.entry, Vec3(*home[:3])) if home
                else nearby_threat_count(mob, living, state))


def _key(spawn):
    return spawn.entry, round(spawn.x), round(spawn.y), round(spawn.z)


def hunt_loners(driver, spawns, entries, routes, nav=None):
    """Start of a hunt step: remember what is hunted (combat._run_hunt)."""
    last = _loners(driver)
    if last is not None and last.routes is routes and last.entries == tuple(entries):
        return
    try:
        driver.loners = Loners(driver, spawns, entries, routes, nav=nav) if hasattr(spawns, 'find') else None
    except AttributeError:
        pass


def _loners(driver):
    loners = getattr(driver, 'loners', None)
    return loners if isinstance(loners, Loners) else None


def loners_only(driver, state, where, targets, living, log):
    """The live quest targets he goes for from here: none of a crowd while others stand apart."""
    loners = _loners(driver)
    if loners is None:
        return targets
    loners.note(where, living)
    if not targets:
        return targets
    most = loners.fewest(state, where)
    good = [m for m in targets if loners.around(state, where, m, living) <= most]
    if not good:
        log(f'{len(targets)} of them here, all in a crowd; going to one that stands apart')
    elif loners.nav is not None and len(loners.left(state, where)) > len(good):
        # From here only straight past an enemy far too strong: the planner takes him round to a place.
        clear = [m for m in good if loners.way(state, where, m.position) is not None]
        if not clear and not loners.clear_sites(state, where):
            return good             # nobody can be walked up to: harpies in the air, a camp on a ledge
        if not clear:
            log(f'{len(good)} of them here, none with a safe way straight to it; going round to one')
        return clear
    return good


def lone_sites(driver, state, candidates, log):
    """Hunting places, those with the fewest others around first; None of a crowd while others are left."""
    loners = _loners(driver)
    where = loners and loners.where
    if where is None or len(candidates) < 2:
        return candidates
    left, most = loners.left(state, where), loners.fewest(state, where)
    crowds = {_key(s): n for s, n in left.items() if n <= most}
    chosen = [c for c in candidates if _key(c) in crowds]
    if not chosen:
        return candidates
    ways = loners.clear_sites(state, where)
    chosen = [c for c in chosen if _key(c) in ways] or chosen
    yards = lambda c: ways.get(_key(c), c.position.distance_to(where.position))
    chosen.sort(key=lambda c: yards(c)+APART_YARDS*crowds[_key(c)])
    log(f'{len(chosen)} of {len(candidates)} places to hunt have at most {most} other enemy near; '
        f'the next is {yards(chosen[0]):.0f} yards away')
    return chosen


def one_at_a_time(driver, state, where, entry):
    """Others of its kind stand apart: no pair is worth taking for this one."""
    loners = _loners(driver)
    return loners is not None and entry in loners.entries and loners.fewest(state, where) <= FEW
