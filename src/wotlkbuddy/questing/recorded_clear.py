"""Clear a place the way the operator did: his route, his stands, his targets.

The operator, 20261222: 'you need to clear out every monster on the way up ...
i gave you a full path and strategy'. In recorded_clears/ each line is a point
of his walk; one with a creature is where he stood and what he shot from there.
Between two points there are two questions only: is there an enemy in the way
that he can hit from here, and would it come alone. Then he shoots, or waits
for the patrol that spoils it. None of the general travel scans run here:
20261223-050438 he picked the right enemy, watched it for twenty seconds
through four of them, and one walked him into the patrol without a shot fired.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from math import hypot
from pathlib import Path
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

SHOT_YARDS = 33.
AHEAD_YARDS = 15.       # of the walk, in which nobody may be left to notice him
JOIN_YARDS = 60.        # by foot, to the nearest point of the route
BACK_YARDS = 15.        # to a stand, when he joins the route halfway
PATROL_WAIT = 50.       # longer than one lap of the keep patrols
COVER_YARDS = 22.       # back down the way he came, to where only the one he shot follows
RUN_YARDS = 7.
QUIET_YARDS = 45.       # and to eat
MEAL_SECONDS = 35.
AT_HOME = 10.           # a recorded target wanders this far from where it was shot
PAIR_SECONDS = 42.
NO_WAY_UP = 4.
INSIDE_YARDS = 80.      # by foot, from where he landed
NUDGE_SECONDS = 60.     # the game marks him away after five idle minutes and logs him out after thirty
STUCK_WALKS = 12        # in a row that got him no further along the route; fights and corpses break some off too
HEALTH, MANA = .90, .45     # the operator pulled at full health and about half mana


@dataclass(frozen=True)
class Stop:
    point: Vec3
    entry: int = 0
    target: Vec3 | None = None


class Route(tuple):
    """The stops, and beside them a place he can fall into: its floor, the way out of it, and the wall top that leads on."""
    hole: tuple = ()
    out: tuple = ()
    rim: tuple = ()
    wait: tuple = ()        # past a drop: where to wait for the Hearthstone, the only way out worth taking

    @property
    def drop(self):
        """Index of the first point that has no way back, or None."""
        if not self.out or self.out[-2].z - self.out[-1].z < NO_WAY_UP:
            return None
        return min(range(len(self)), key=lambda i: self[i].point.distance_to(self.out[-1]))


@lru_cache(maxsize=1)
def routes():
    found = []
    for path in sorted((Path(__file__).parent / 'recorded_clears').glob('*.tsv')):
        stops, beside = [], {'hole': [], 'out': [], 'rim': [], 'wait': []}
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line or line.startswith('#'):
                continue
            cells = line.split('\t')
            if cells[0] in beside:
                beside[cells[0]].append(Vec3(*map(float, cells[1:])))
                continue
            x, y, z, *rest = map(float, cells)
            stops.append(Stop(Vec3(x, y, z), int(rest[0]), Vec3(*rest[1:])) if rest else Stop(Vec3(x, y, z)))
        route = Route(stops)
        for name, points in beside.items():
            setattr(route, name, tuple(points))
        found.append(route)
    return tuple(found)


def route_to(map_id, destination):
    """The recorded route that ends at this place, or on any side of the object there, or ()."""
    return next((r for r in routes() if map_id == 0 and r[-1].point.distance_to(destination) <= 9.), ())


def last_stand(route, i):
    """The operator's stand at or just before this point: he chose them out of the patrols' sight."""
    back, walked = i, 0.
    while back > 0 and route[back].target is None:
        walked += route[back].point.distance_to(route[back - 1].point)
        back -= 1
    return back if walked <= BACK_YARDS else i


def safe_side(map_id, corpse):
    """Dead below a drop: the points above it that are near enough to his body to come back to life on."""
    from wotlkbuddy.questing.resurrection_site import TARGET_OFFSET, in_reclaim_ring
    for route in routes():
        if map_id == 0 and route.drop is not None and abs(corpse.z - route.out[-1].z) <= 4.:
            above = tuple(s.point for s in route[:route.drop] if not in_the_hole(route, s.point)
                          and in_reclaim_ring(s.point, corpse) and s.point.distance_to(corpse) <= TARGET_OFFSET)
            if above:
                return above
    return ()


def climbed(map_id, corpse):
    """The recorded points up to where he died: the ground behind him, already cleared."""
    above = safe_side(map_id, corpse)
    if above:
        return above
    for route in routes():
        gap, i = min((s.point.distance_to(corpse), i) for i, s in enumerate(route))
        if map_id == 0 and gap <= 16.:
            return tuple(s.point for s in route[:i + 1])
    return ()


def on_the_rim(route, here):
    return any(p.distance_to(here) <= 1.5 for p in getattr(route, 'rim', ())[:-1])


def in_the_hole(route, here):
    return on_the_rim(route, here) or any(abs(p.z - here.z) <= 1.2 and p.distance_to(here) <= 2.6
                                          for p in getattr(route, 'hole', ()))


def join(route, nav, world):
    """Index of the point with the shortest walk from here, without passing the camp outside, or None.

    By the walk, not the straight line: from the far side of the second floor
    the nearest point is on the floor above, past everyone he has not fought.
    """
    here, walks = world.position, []
    if in_the_hole(route, here):
        return 0            # he climbs out first, and goes on from there
    for i, stop in enumerate(route):
        if stop.point.distance_to(here) > JOIN_YARDS:
            continue
        path = nav.find_path(world.map_id, here, stop.point)
        if path and path[-1].distance_to(stop.point) <= 3.:
            walks.append((sum(a.distance_to(b) for a, b in zip(path, path[1:])), i))
    walk, i = min(walks, default=(JOIN_YARDS + 1., 0))
    return last_stand(route, i) if walk <= JOIN_YARDS else None


def corners(path):
    """Only the points where the way bends: every stop to turn costs him a hit."""
    out = []
    for i, point in enumerate(path):
        if out and i < len(path) - 1:
            a, b = out[-1], path[i + 1]
            if a.distance_to(point) + point.distance_to(b) - a.distance_to(b) < .15 and a.distance_to(b) < 8.:
                continue
        out.append(point)
    return out


class Clear:
    def __init__(self, route, *, driver, nav, travel, sample, sleep, log, now=monotonic, done=lambda state: False):
        self.route, self.driver, self.nav, self.travel = route, driver, nav, travel
        self.sample, self.sleep, self.log, self.now = sample, sleep, log, now
        self.skipped = {}       # guid -> where he stood when it could not be shot
        self.fights = 0
        self.index = 0
        self.done = done        # what he came for is finished; the rest of the way does not matter

    # --- what is in the way -------------------------------------------------

    def survey(self):
        from wotlkbuddy.questing.isolation import note_positions
        state, where = self.sample()
        state, enemies, _ = self.driver.awareness.survey(state, where, probe=False)
        note_positions(self.driver, enemies)
        return state, where, enemies

    def ahead(self, way, here):
        points, walked = [here], 0.
        for point in way:
            walked += points[-1].distance_to(point)
            if walked > AHEAD_YARDS:
                break
            points.append(point)
        return points

    def in_the_way(self, state, where, enemies, points, stop=None):
        """Everyone he can hit from here who would notice him on the next stretch, and the recorded target."""
        from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
        from wotlkbuddy.questing.encounter import gray_to
        from wotlkbuddy.questing.isolation import notice_yards
        from wotlkbuddy.questing.patrol_walk import coming
        from wotlkbuddy.questing.sight import no_shot, visible_gap
        here, found = where.position, []
        for m in enemies:
            if (m.health <= 0 or gray_to(state.player, m) or unwinnable_enemy(state.player, m)
                    or m.position.distance_to(here) > SHOT_YARDS or no_shot(where.map_id, here, m.position)
                    or here.distance_to(self.skipped.get(m.guid, Vec3(1e9, 0., 0.))) < 3.):
                continue
            recorded = (stop is not None and stop.target is not None and m.entry == stop.entry
                        and m.position.distance_to(stop.target) <= AT_HOME)
            reach = notice_yards(state.player, m) + 2.
            if (recorded or visible_gap(where.map_id, m.position, points, reach) <= reach
                    # a patrol that will find him here: shot while it is on its own
                    or coming(self.driver, where.map_id, m, here, reach, within=PAIR_SECONDS)):
                found.append(m)
        return found

    def best(self, state, where, enemies, wanted, spot=None):
        """(forecast, does a patrol spoil it) for the one that brings the fewest, then the nearest."""
        from wotlkbuddy.questing.encounter import gray_to
        from wotlkbuddy.questing.isolation import forecast, notice_yards
        from wotlkbuddy.questing.patrol_walk import coming, on_its_loop
        spot = spot or where.position
        found = [forecast(m, enemies, spot, player=state.player, driver=self.driver, map_id=where.map_id)
                 for m in wanted]
        if not found:
            return None, False
        f = min(found, key=lambda f: (f.count, f.chosen.position.distance_to(spot)))
        # A second enemy takes as long again: nobody may walk in on that either.
        late = f.count > 1 and any(
            m.guid not in {f.chosen.guid, *(j.guid for j in f.joiners)} and not gray_to(state.player, m)
            and coming(self.driver, where.map_id, m, spot, notice_yards(state.player, m) + 1.,
                       within=PAIR_SECONDS) for m in enemies)
        return f, late or any(on_its_loop(self.driver, where.map_id, j) for j in f.joiners)

    def behind(self, here, yards):
        """Paths [here, ... point] back along the route he has cleared, nearest first."""
        out, path, walked = [], [here], 0.
        for i in range(self.index, -1, -1):
            point = self.route[i].point
            step = path[-1].distance_to(point)
            if step > 12.:
                break           # a mesh leg outside: no step-by-step way back is known
            if step < .5:
                continue
            walked += step
            if walked > yards:
                break
            path.append(point)
            out.append(tuple(path))
        return out

    def quiet(self, state, where, enemies, spot, seconds=MEAL_SECONDS):
        """Nobody sees him here, and no patrol will walk past before he has eaten."""
        from wotlkbuddy.questing.encounter import gray_to
        from wotlkbuddy.questing.isolation import notice_yards
        from wotlkbuddy.questing.patrol_walk import coming
        from wotlkbuddy.questing.sight import visible_gap
        reach = lambda m: notice_yards(state.player, m) + 1.
        return all(m.health <= 0 or gray_to(state.player, m) or (
            visible_gap(where.map_id, m.position, (spot,), reach(m)) > reach(m)
            and coming(self.driver, where.map_id, m, spot, reach(m), within=seconds) is None) for m in enemies)

    def cover(self, state, where, enemies, wanted):
        """(enemy, path back) where he can shoot one from here and only that one follows him down."""
        from wotlkbuddy.questing.isolation import forecast
        here = where.position
        for m in sorted(wanted, key=lambda m: m.position.distance_to(here)):
            if self.walks(where, m):
                continue
            others = [o for o in enemies if o.guid != m.guid]
            for path in self.behind(here, COVER_YARDS):
                if not all(self.quiet(state, where, others, p, seconds=6.) for p in path[-2:]):
                    break       # someone else sees him on the way down
                if path[-1].distance_to(here) >= 4. and self.unanswered(state, where, m, enemies) and forecast(
                        m, enemies, path[-1], player=state.player, driver=self.driver,
                        map_id=where.map_id).count == 1:
                    return m, path
        return None

    def unanswered(self, state, where, mob, enemies, seconds=5.):
        """No patrol is beside this one, or will be, by the time the shot lands."""
        from wotlkbuddy.questing.encounter import ASSIST_YARDS, gray_to
        from wotlkbuddy.questing.patrol_walk import coming
        return all(m.guid == mob.guid or m.health <= 0 or gray_to(state.player, m)
                   or coming(self.driver, where.map_id, m, mob.position, ASSIST_YARDS + 2., within=seconds) is None
                   for m in enemies)

    def walks(self, where, m):
        from wotlkbuddy.questing.patrol_walk import on_its_loop
        return on_its_loop(self.driver, where.map_id, m)

    # --- fighting -----------------------------------------------------------

    def turn_to(self, point, state):
        from wotlkbuddy.live.face_point import face_point
        driver = self.driver
        face_point(point, capture=lambda: self.fresh(state, .05), keyboard=driver.keyboard,
                   position=driver.combat_position,
                   stop_requested=lambda: driver.emergency_stop_requested() or not driver.wow_is_foreground())

    def run_to(self, path):
        """Turn and run, point by point, whatever is chasing him."""
        from wotlkbuddy.combat.mage_tactics import backward_pulse
        for point in corners(path):
            for _ in range(3):
                state, where = self.sample()
                gap = where.position.distance_to(point)
                if gap < .7:
                    break
                self.turn_to(point, state)
                backward_pulse(self.driver, self.sleep, min(gap, 8.) / RUN_YARDS, 'forward')

    def drop_back(self, back):
        try:
            self.run_to(back[1:])
        except LiveControlError as exc:
            self.log(f'Dropping back stopped: {exc}')

    def defend(self, state):
        """Fight until it is over. A broken-off fight is taken up again, not walked away from."""
        for _ in range(6):
            if not state.player.in_combat:
                return state
            self.fights += 1
            try:
                state = self.driver.on_aggro(state)
            except LiveControlError as exc:
                state = self.sample()[0]        # raises on death, lost focus or Escape
                self.log(f'Still fighting ({exc})')
        return state

    def rest(self, state, health=HEALTH, mana=MANA):
        from wotlkbuddy.combat.mage_supplies import maintain_mage_supplies
        full = lambda s: (s.player.health >= health * s.player.max_health
                          and s.resources.mana >= mana * s.resources.max_mana)
        for _ in range(4):
            if state.player.in_combat:
                state = self.defend(state)
            if full(state):
                break
            state = self.go_where_it_is_quiet(state)
            if state.player.in_combat:
                continue
            try:
                maintain_mage_supplies(capture=lambda: self.sample()[0], driver=self.driver, log=self.log,
                                       sleep=self.sleep, health_goal=.98, mana_goal=.85)
            except LiveControlError as exc:
                self.log(f'Rest interrupted: {exc}')
            state = self.sample()[0]
        return state

    def go_where_it_is_quiet(self, state):
        """Back along his own way to eat out of everyone's sight; never out of the place."""
        state, where, enemies = self.survey()
        if state.player.in_combat or self.quiet(state, where, enemies, where.position):
            return state
        path = next((p for p in self.behind(where.position, QUIET_YARDS)
                     if self.quiet(state, where, enemies, p[-1])), None)
        if path is None:
            self.log('No quiet place on the way back; eating here')
            return state
        self.log(f'Eating {path[-1].distance_to(where.position):.0f}y back, where no patrol passes')
        self.walk(path, where.map_id)
        return self.sample()[0]

    def shoot(self, state, mob, wanted, back=()):
        """Turn, select, fire; the fight that follows is fought out, at the end of `back` if given."""
        def fight(state):
            if back and state.player.in_combat:
                self.drop_back(back)
                state = self.sample()[0]
            return self.defend(state)

        from wotlkbuddy.live.face_point import face_point
        from wotlkbuddy.questing.threat_scan import execute_preemptive_pull
        driver, aware, before = self.driver, self.driver.awareness, self.fights
        fresh = lambda s, delay=.15: self.fresh(s, delay)
        stop = lambda: driver.emergency_stop_requested() or not driver.wow_is_foreground()
        try:
            state = face_point(mob.position, capture=lambda: fresh(state, .05), keyboard=driver.keyboard,
                               position=driver.combat_position, stop_requested=stop)
            aware.last_tab = float('-inf')
            getattr(aware, 'missed', {}).pop(mob.guid, None)
            state = aware.acquire(state, mob.guid, mob.entry)
            mob = next((m for m in wanted if m.guid == state.player.target_guid), mob)
            if not state.player.in_combat and state.player.target_guid == mob.guid:
                state = driver.face_combat_target(state)
            if not state.player.in_combat and state.player.target_guid == mob.guid:
                state = execute_preemptive_pull(state, mob.guid, mob.entry, driver=driver, fresh=fresh,
                                                defend=fight, finish=lambda s: s, blocked=set(), log=self.log)
        except LiveControlError as exc:
            state = self.sample()[0]
            self.log(f'Pull broken off: {exc}')
        state = fight(state)
        if self.fights == before:       # nothing came of it: not again from this spot
            self.skipped[mob.guid] = self.sample()[1].position
        return state

    def fresh(self, before, delay):
        for _ in range(12):
            self.sleep(delay)
            state = self.sample()[0]
            if state.sequence != before.sequence:
                return state
        raise LiveControlError('Telemetry stalled while clearing')

    def clear(self, way, stop=None):
        """Shoot everyone who would notice him on `way` from here, one at a time."""
        waited = self.now()
        for _ in range(600):
            state, where, enemies = self.survey()
            if state.player.in_combat:
                self.defend(state)
                waited = self.now()
                continue
            if self.done(state):
                return
            wanted = self.in_the_way(state, where, enemies, self.ahead(way, where.position), stop)
            f, patrol = self.best(state, where, enemies, wanted)
            if f is None:
                self.rest(state)        # he never walked on hurt
                return
            before = state.player.health
            state = self.rest(state, *((.95, .6) if f.count > 1 else (HEALTH, MANA)))
            after = self.sample()[1]
            if after.position.distance_to(where.position) > 2.5:
                return          # he went back to eat: the walk brings him here again
            if state.player.health != before or state.player.in_combat:
                continue        # things have moved while he ate: look again
            if f.count > 1:
                found = self.cover(state, where, enemies, wanted)
                if found:
                    mob, back = found
                    self.log(f'Clearing: {mob.name} L{mob.level}; {f.count} would come here, so he shoots it and '
                             f'drops back {back[-1].distance_to(where.position):.0f}y, where it follows alone')
                    self.shoot(state, mob, [mob], back)
                    waited = self.now()
                    continue
                if patrol and self.now() - waited < PATROL_WAIT:
                    self.sleep(.5)
                    continue
            others = f'; {", ".join(f.reasons)}' if f.joiners else ', alone'
            self.log(f'Clearing: {f.chosen.name} L{f.chosen.level}, '
                     f'{f.chosen.position.distance_to(where.position):.0f}y{others}')
            self.shoot(state, f.chosen, wanted)
            waited = self.now()

    def let_the_patrol_pass(self, index):
        """Stay out of sight until the next recorded target would come alone."""
        after = next((s for s in self.route[index + 1:index + 8] if s.target is not None), None)
        started, said = self.now(), False
        while after is not None and self.now() - started < PATROL_WAIT:
            state, where, enemies = self.survey()
            if state.player.in_combat:
                self.defend(state)
                continue
            target = [m for m in enemies if m.entry == after.entry and m.health > 0
                      and m.position.distance_to(after.target) <= AT_HOME]
            f, patrol = self.best(state, where, enemies, target, after.point)
            if f is None or f.count == 1 or not patrol:
                break
            low, _ = self.best(state, where, enemies, target)
            if low.count == 1 and self.unanswered(state, where, low.chosen, enemies, 8.):
                if self.fetch(low.chosen, index):
                    return
                continue
            if not said:
                self.log(f'Waiting here for a patrol to pass before {f.chosen.name}: {", ".join(f.reasons)}')
                said = True
            self.sleep(.4)
        if said:
            self.driver.gap_open_until = monotonic() + 8.

    def fetch(self, mob, index):
        """Step up to where he can hit it, and bring it back down here, out of the patrol's sight.

        The operator did this on the landing below the shelf: the patrol passes
        every 22 s, so nobody has time for a whole fight up there. False when the
        patrol was back before the shot: down again, and wait for the next gap.
        """
        from wotlkbuddy.questing.isolation import forecast
        from wotlkbuddy.questing.sight import no_shot
        up = [s.point for s in self.route[index:index + 8]]
        self.log(f'Clearing: a patrol passes {mob.name} too often to fight it there; bringing it back here')
        for i, point in enumerate(up[1:], 1):
            back = up[i::-1]
            try:
                self.run_to((point,))
            except LiveControlError as exc:
                self.log(f'Going up stopped: {exc}')
            state, where, enemies = self.survey()
            seen = next((m for m in enemies if m.guid == mob.guid and m.health > 0), None)
            if state.player.in_combat:
                self.drop_back(back)
                self.defend(self.sample()[0])
                return True
            if seen is None:
                return True
            if not no_shot(where.map_id, where.position, seen.position):
                if (forecast(seen, enemies, back[-1], player=state.player, driver=self.driver,
                             map_id=where.map_id).count > 1
                        or not self.unanswered(state, where, seen, enemies)):
                    self.drop_back(back)
                    return False
                self.shoot(state, seen, [seen], back)
                return True
        return True

    # --- walking ------------------------------------------------------------

    def leg(self, index, here, map_id):
        """The walk to the next stand (or eight points on), with mesh paths over the long gaps."""
        end = index
        while end < len(self.route) - 1 and self.route[end].target is None and end < index + 8:
            if self.in_the_hole(self.route[end].point):
                break           # the next point is up the jump
            end += 1
        path = [here]
        for stop in self.route[index:end + 1]:
            gap = path[-1].distance_to(stop.point)
            if gap > 6.:
                path.extend(self.nav.find_path(map_id, path[-1], stop.point)[1:-1])
            if gap > .5:
                path.append(stop.point)
        return end, path

    def short_way(self, map_id, a, b):
        """Back onto the way he was walking; off the rim of a wall, the mesh leads round through the camp."""
        path = self.nav.find_path(map_id, a, b)
        return path if sum(p.distance_to(q) for p, q in zip(path, path[1:])) <= 2. * a.distance_to(b) + 10. else []

    def walk(self, path, map_id, on_threat=None, every=5.):
        try:
            return self.travel(
                path, sample=self.sample, keyboard=getattr(self.driver, 'keyboard', self.driver),
                stop_requested=self.driver.emergency_stop_requested, expected_quest_id=None,
                expected_map_id=map_id, max_seconds=600, progress=self.log, on_aggro=self.defend,
                max_aggro_fights=5, on_threat=on_threat, threat_check_yards=every, waypoint_spacing=6.,
                continuous_forward=True, fast_observe=getattr(self.driver, 'fast_travel_observe', None),
                can_traverse=lambda a, b: True,     # he walked it; the mesh ray calls the gate shut
                replan_path=lambda a, b: self.short_way(map_id, a, b), sleep=self.sleep, now=self.now
                ).stopped_reason
        except LiveControlError as exc:
            state = self.sample()[0]
            if state.player.in_combat or self.done(state):
                return str(exc)     # noticed as he set off: fought first, then he sets off again
            raise

    def look_every(self, path):
        """Short steps (3 is the least follow_world_path takes) where someone up the path will notice him."""
        from wotlkbuddy.questing.encounter import gray_to
        from wotlkbuddy.questing.isolation import notice_yards
        from wotlkbuddy.questing.sight import visible_gap
        state, where, enemies = self.survey()
        reach = lambda m: notice_yards(state.player, m) + 2.
        return 3. if any(m.health > 0 and not gray_to(state.player, m) and visible_gap(
            where.map_id, m.position, path, reach(m)) <= reach(m) for m in enemies) else 5.

    def look(self, index):
        def on_threat(state, where, legs):
            self.index = self.nearest(where, index)
            self.clear(legs)
            state = self.sample()[0]
            if self.done(state):
                raise LiveControlError('What he came for is done')      # not one step further, hurt as he is
            return state
        return on_threat

    def nearest(self, where, around):
        window = range(max(0, around - 6), min(len(self.route), around + 12))
        return min(window, key=lambda i: (abs(self.route[i].point.z - where.position.z) > 3.,
                                          self.route[i].point.distance_to(where.position)))

    def run(self, index):
        self.log(f'Recorded clear: from point {index + 1} of {len(self.route)}')
        driver, tries, farthest, stopped = self.driver, 0, -1, ''
        driver.rests_for_himself = driver._withdrawing_to_rest = True
        try:
            for _ in range(300):
                state, where = self.sample()
                if state.player.in_combat:
                    self.defend(state)
                    continue
                if self.done(state):
                    self.log('Recorded clear: what he came for is done')
                    self.rest(state)
                    return
                if self.in_the_hole(where.position):
                    self.climb_out(where.position)
                    index = self.nearest(self.sample()[1], index)
                    continue
                tries, farthest = (0, index) if index > farthest else (tries + 1, farthest)
                if tries >= STUCK_WALKS:
                    raise LiveControlError(f'Recorded clear gets no further than point {farthest + 1}: {stopped}')
                self.index = index
                end, path = self.leg(index, where.position, where.map_id)
                if len(path) >= 2:
                    stopped = self.walk(path, where.map_id, self.look(index), self.look_every(path))
                    if stopped != 'complete':
                        index = self.nearest(self.sample()[1], index)
                        continue
                self.index = end
                self.step_onto_the_stand(end)
                self.clear([s.point for s in self.route[end + 1:]], self.route[end])
                after = self.sample()[1]
                if after.position.distance_to(self.route[end].point) > 4.:
                    index = self.nearest(after, end)      # dropped back to fight or eat
                    continue
                if end == len(self.route) - 1:
                    self.log('Recorded clear: the way is clear and he is at the end of it')
                    return
                self.let_the_patrol_pass(end)
                index = end + 1
            raise LiveControlError('Recorded clear took too many steps')
        finally:
            driver.rests_for_himself = driver._withdrawing_to_rest = False

    def in_the_hole(self, here):
        return in_the_hole(self.route, here)

    def climb_out(self, here):
        """Walk the known way out of the hole beside the route, and jump the ledge at its end.

        Live 20261223-162310: he slid into a gully with no way out on foot and
        ran at its wall until the operator took over.
        """
        out, rim = self.route.out, self.route.rim
        self.log('The way goes on past a jump: walking to the take-off')
        nearest = lambda points: min(range(len(points)), key=lambda i: points[i].distance_to(here))
        for _ in range(4):
            if not on_the_rim(self.route, here):
                first = nearest(out[:-1])
                far = out[first].distance_to(here) > 6.
                self.run_to([*(self.nav.find_path(0, here, out[first])[1:-1] if far else ()), *out[first:-1]])
                state, where = self.sample()
                if state.player.in_combat:
                    return
                if where.position.distance_to(out[-2]) <= 2.5:
                    self.jump_to(out[-1])
                here = self.sample()[1].position
            if on_the_rim(self.route, here):        # too narrow for the ordinary walk, which cuts its corners
                self.run_to(rim[nearest(rim):])
                here = self.sample()[1].position
            if not self.in_the_hole(here):
                self.log('Past the jump')
                return
        raise LiveControlError('Could not jump out of the hole beside the route')

    def jump_to(self, point):
        from wotlkbuddy.live.control import JUMP_SCANCODE, _MOVEMENT_SCANCODES
        state, where = self.sample()
        gap = hypot(point.x - where.position.x, point.y - where.position.y)     # a drop is no longer run
        self.turn_to(point, state)
        keyboard, forward = self.driver.keyboard, _MOVEMENT_SCANCODES['forward']
        if self.driver.emergency_stop_requested() or not self.driver.wow_is_foreground():
            raise LiveControlError('Jump interrupted')
        keyboard.key_down(forward)
        try:
            self.sleep(.1)
            keyboard.key_down(JUMP_SCANCODE)
            try:
                self.sleep(.1)
            finally:
                keyboard.key_up(JUMP_SCANCODE)
            self.sleep(max(.7, gap / RUN_YARDS - .1))
        finally:
            keyboard.key_up(forward)
        self.sleep(.3)

    def step_onto_the_stand(self, end):
        """On the spot itself, not a yard short: from there the floor's edge can hide the target.

        Live 20261223-060120: 1.1 yards short of the landing below the shelf he
        saw nobody to shoot, walked on and had two on him.
        """
        stop, (state, where) = self.route[end], self.sample()
        if stop.target is not None and not state.player.in_combat and where.position.distance_to(stop.point) > .7:
            try:
                self.run_to((stop.point,))
            except LiveControlError as exc:
                self.sample()
                self.log(f'Not quite at the recorded stand: {exc}')


def clear_the_way(world, destination, *, driver, nav, travel, sample, sleep, log, now=monotonic):
    """Follow the recorded route to `destination` from here. False when he is not on it yet."""
    route = route_to(world.map_id, destination)
    index = join(route, nav, world) if route else None
    if index is None:
        return False
    Clear(route, driver=driver, nav=nav, travel=travel, sample=sample, sleep=sleep, log=log, now=now).run(index)
    return True


def route_past(map_id, places):
    """The recorded route that goes past, or shoots at, every one of these places, or ()."""
    return next((r for r in routes() if map_id == 0 and places and all(
        min((s.target or s.point).distance_to(p) for s in r) <= 15. for p in places)), ())


def clear_for_quest(services, profile, quest_id, wanted, *, driver, nav, travel, world_position):
    """An objective (`wanted` finds it) along a recorded route: walk to where the route starts and clear along it.

    Live 20261221-060054: in the cave of Beren's Peril he hunted the nearest
    one, met two and three at a time in the first room and died there a dozen
    times. Fenris Keep, cleared along a route, went without a death.
    """
    from wotlkbuddy.questing.camp_access import terrain_access_failure
    hunt = services.telemetry
    owner = hunt.guid

    def sample():
        state = hunt.capture()
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW no longer has focus')
        if state.truncated or state.player.guid != owner or state.player.dead:
            raise LiveControlError('Character/telemetry changed or died during combat')
        return state, world_position(state)[1]

    def still_wanted(state):
        try:
            objective = wanted(profile, state, quest_id)
        except LiveControlError:
            return ()           # the journal is between two kills or no kill quest: the hunt says which
        return objective and route_past(0, objective[0].hotspots)

    route = still_wanted(hunt.capture())
    if not route:
        return
    state, world = sample()
    if world.map_id != 0:
        return
    for _ in range(40):         # a long walk comes back in parts
        if state.player.in_combat:
            services.clear_remaining_aggro(state)
        index = join(route, nav, world)
        if index is not None:
            Clear(route, driver=driver, nav=nav, travel=travel, sample=sample, sleep=hunt.sleep, log=hunt.log,
                  now=hunt.now, done=lambda s: not still_wanted(s)).run(index)
            return
        hunt.log(f'Recorded clear: walking to where the route starts, {world.position.distance_to(route[0].point):.0f}y')
        try:
            services.navigate(state, route[0].point, camp_transit=True)
        except LiveControlError as exc:
            if not terrain_access_failure(exc):
                raise
            hunt.log(f'Recorded clear: no way to its start from here ({exc}); hunting as usual')
            return
        before, (state, world) = world, sample()
        if world.position.distance_to(before.position) < 2. and not state.player.in_combat:
            return              # no way there from here: the ordinary hunt has other ways


def shut_in(route, nav, map_id, place):
    """He is where the drop of this route leads, and the way out on foot is round by the gate."""
    if map_id != 0 or route.drop is None or place.distance_to(route.out[-1]) > INSIDE_YARDS:
        return False
    try:
        path = nav.find_path(map_id, place, route.out[-1])
    except (OSError, RuntimeError, ValueError, TimeoutError):
        return False
    return bool(path) and path[-1].distance_to(route.out[-1]) <= 3. and sum(
        a.distance_to(b) for a, b in zip(path, path[1:])) <= INSIDE_YARDS


def wait_for_the_stone(state, world, destination, *, capture, driver, nav, world_position, log, now, sleep,
                       bound=lambda: True):
    """Below a drop, with somewhere else to go and the Hearthstone cooling: out of sight until it is ready.

    Live 20261225-183755: the prisoner was free, the stone had 17 minutes to
    go, and he set off for the gate on foot, past eighteen guards. Three at
    once killed him forty yards on.
    """
    from wotlkbuddy.combat.mage_tactics import backward_pulse
    from wotlkbuddy.live.world_travel import follow_world_path
    route = next((r for r in routes() if r.wait and shut_in(r, nav, world.map_id, world.position)), None)
    if route is None or shut_in(route, nav, world.map_id, destination) or not bound():
        return state, world
    owner, spot = state.player.guid, route.wait[0]

    def sample():
        seen = capture()
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW no longer has focus')
        if seen.truncated or seen.player.guid != owner or seen.player.dead:
            raise LiveControlError('Character/telemetry changed or died while waiting for the Hearthstone')
        return seen, world_position(seen)[1]

    waiter = Clear(route, driver=driver, nav=nav, travel=follow_world_path, sample=sample, sleep=sleep, log=log, now=now)
    left = state.hearth.cooldown_remaining
    log(f'No way out on foot but the gate and its guards: waiting out of sight for the Hearthstone ({left/60:.0f} min)')
    deadline, nudged, turn = now() + left + 60., now(), 'turn-left'
    while now() < deadline:
        state, world = sample()
        if state.player.in_combat:
            waiter.defend(state)
        elif world.position.distance_to(spot) > 5.:
            waiter.walk(nav.find_path(world.map_id, world.position, spot), world.map_id)
            waiter.rest(sample()[0])
        elif state.hearth is not None and state.hearth.cooldown_remaining == 0:
            log('The Hearthstone is ready')
            break
        else:
            waiter.rest(state)
            if now() - nudged >= NUDGE_SECONDS:
                nudged = now()
                backward_pulse(driver, sleep, .05, turn)
                turn = 'turn-right' if turn == 'turn-left' else 'turn-left'
            sleep(1.)
    return sample()
