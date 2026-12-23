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
from pathlib import Path
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError

SHOT_YARDS = 33.
AHEAD_YARDS = 15.       # of the walk, in which nobody may be left to notice him
JOIN_YARDS = 60.        # by foot, to the nearest point of the route
BACK_YARDS = 15.        # to a stand, when he joins the route halfway
PATROL_WAIT = 50.       # longer than one lap of the keep patrols
AT_HOME = 10.           # a recorded target wanders this far from where it was shot
PAIR_SECONDS = 42.
HEALTH, MANA = .90, .45     # the operator pulled at full health and about half mana


@dataclass(frozen=True)
class Stop:
    point: Vec3
    entry: int = 0
    target: Vec3 | None = None


@lru_cache(maxsize=1)
def routes():
    found = []
    for path in sorted((Path(__file__).parent / 'recorded_clears').glob('*.tsv')):
        stops = []
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line or line.startswith('#'):
                continue
            cells = line.split('\t')
            x, y, z, *rest = map(float, cells)
            stops.append(Stop(Vec3(x, y, z), int(rest[0]), Vec3(*rest[1:])) if rest else Stop(Vec3(x, y, z)))
        found.append(tuple(stops))
    return tuple(found)


def route_to(map_id, destination):
    """The recorded route that ends at this place, or ()."""
    return next((r for r in routes() if map_id == 0 and r[-1].point.distance_to(destination) <= 6.), ())


def last_stand(route, i):
    """The operator's stand at or just before this point: he chose them out of the patrols' sight."""
    back, walked = i, 0.
    while back > 0 and route[back].target is None:
        walked += route[back].point.distance_to(route[back - 1].point)
        back -= 1
    return back if walked <= BACK_YARDS else i


def join(route, nav, world):
    """Index of the point he can walk to from here without passing the camp outside, or None."""
    here = world.position
    near = sorted((s.point.distance_to(here), i) for i, s in enumerate(route)
                  if abs(s.point.z - here.z) <= 4. and s.point.distance_to(here) <= JOIN_YARDS)
    if near and near[0][0] <= 8.:
        return last_stand(route, near[0][1])
    for _, i in near[:4]:
        path = nav.find_path(world.map_id, here, route[i].point)
        if (path and path[-1].distance_to(route[i].point) <= 3.
                and sum(a.distance_to(b) for a, b in zip(path, path[1:])) <= JOIN_YARDS):
            return last_stand(route, i)
    return None


class Clear:
    def __init__(self, route, *, driver, nav, travel, sample, sleep, log, now=monotonic):
        self.route, self.driver, self.nav, self.travel = route, driver, nav, travel
        self.sample, self.sleep, self.log, self.now = sample, sleep, log, now
        self.skipped = {}       # guid -> where he stood when it could not be shot
        self.fights = 0

    # --- what is in the way -------------------------------------------------

    def survey(self):
        from wotlkbuddy.questing.isolation import note_positions
        state, where = self.sample()
        state, enemies, _ = self.driver.awareness.survey(state, where, probe=False)
        note_positions(self.driver, enemies)
        return state, where, enemies

    def ahead(self, index, here):
        points, walked = [here], 0.
        for stop in self.route[index:]:
            walked += points[-1].distance_to(stop.point)
            if walked > AHEAD_YARDS:
                break
            points.append(stop.point)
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
            if (recorded or visible_gap(where.map_id, m.position, points) <= reach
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

    # --- fighting -----------------------------------------------------------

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
            try:
                maintain_mage_supplies(capture=lambda: self.sample()[0], driver=self.driver, log=self.log,
                                       sleep=self.sleep, health_goal=.98, mana_goal=.85)
            except LiveControlError as exc:
                self.log(f'Rest interrupted: {exc}')
            state = self.sample()[0]
        return state

    def shoot(self, state, mob, wanted):
        """Turn, select, fire; the fight that follows is fought out."""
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
                                                defend=self.defend, finish=lambda s: s, blocked=set(), log=self.log)
        except LiveControlError as exc:
            state = self.sample()[0]
            self.log(f'Pull broken off: {exc}')
        state = self.defend(state)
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

    def clear(self, index, stop=None):
        """Shoot everyone in the way from here, one at a time."""
        waited = self.now()
        for _ in range(600):
            state, where, enemies = self.survey()
            if state.player.in_combat:
                self.defend(state)
                waited = self.now()
                continue
            wanted = self.in_the_way(state, where, enemies, self.ahead(index, where.position), stop)
            f, patrol = self.best(state, where, enemies, wanted)
            if f is None:
                self.rest(state)        # he never walked on hurt
                return
            if f.count > 1 and patrol and self.now() - waited < PATROL_WAIT:
                self.sleep(.5)
                continue
            before = state.player.health
            state = self.rest(state, *((.95, .6) if f.count > 1 else (HEALTH, MANA)))
            if state.player.health != before or state.player.in_combat:
                continue        # things have moved while he ate: look again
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
            if not said:
                self.log(f'Waiting here for a patrol to pass before {f.chosen.name}: {", ".join(f.reasons)}')
                said = True
            self.sleep(.4)
        if said:
            self.driver.gap_open_until = monotonic() + 8.

    # --- walking ------------------------------------------------------------

    def leg(self, index, here, map_id):
        """The walk to the next stand (or eight points on), with mesh paths over the long gaps."""
        end = index
        while end < len(self.route) - 1 and self.route[end].target is None and end < index + 8:
            end += 1
        path = [here]
        for stop in self.route[index:end + 1]:
            gap = path[-1].distance_to(stop.point)
            if gap > 6.:
                path.extend(self.nav.find_path(map_id, path[-1], stop.point)[1:-1])
            if gap > .5:
                path.append(stop.point)
        return end, path

    def look(self, index):
        def on_threat(state, where, _):
            self.clear(self.nearest(where, index))
            return self.sample()[0]
        return on_threat

    def nearest(self, where, around):
        window = range(max(0, around - 6), min(len(self.route), around + 12))
        return min(window, key=lambda i: (abs(self.route[i].point.z - where.position.z) > 3.,
                                          self.route[i].point.distance_to(where.position)))

    def run(self, index):
        self.log(f'Recorded clear: from point {index + 1} of {len(self.route)}, the way the operator went')
        stuck = 0
        for _ in range(200):
            state, where = self.sample()
            if state.player.in_combat:
                self.defend(state)
                continue
            end, path = self.leg(index, where.position, where.map_id)
            if len(path) >= 2:
                report = self.travel(
                    path, sample=self.sample, keyboard=getattr(self.driver, 'keyboard', self.driver),
                    stop_requested=self.driver.emergency_stop_requested, expected_quest_id=None,
                    expected_map_id=where.map_id, max_seconds=600, progress=self.log, on_aggro=self.defend,
                    max_aggro_fights=5, on_threat=self.look(index), threat_check_yards=5., waypoint_spacing=6.,
                    continuous_forward=True, fast_observe=getattr(self.driver, 'fast_travel_observe', None),
                    can_traverse=lambda a, b: True,     # he walked it; the mesh ray calls the gate shut
                    replan_path=lambda a, b: self.nav.find_path(where.map_id, a, b), sleep=self.sleep, now=self.now)
                if report.stopped_reason != 'complete':
                    after = self.sample()[1]
                    stuck = stuck + 1 if after.position.distance_to(where.position) < 1. else 0
                    if stuck >= 5:
                        raise LiveControlError(f'Recorded clear stopped at point {index + 1}: {report.stopped_reason}')
                    index = self.nearest(after, index)
                    continue
            stuck = 0
            self.clear(end + 1, self.route[end])
            if end == len(self.route) - 1:
                self.log('Recorded clear: the way is clear and he is at the end of it')
                return
            self.let_the_patrol_pass(end)
            index = end + 1
        raise LiveControlError('Recorded clear took too many steps')


def clear_the_way(world, destination, *, driver, nav, travel, sample, sleep, log, now=monotonic):
    """Follow the recorded route to `destination` from here. False when he is not on it yet."""
    route = route_to(world.map_id, destination)
    index = join(route, nav, world) if route else None
    if index is None:
        return False
    Clear(route, driver=driver, nav=nav, travel=travel, sample=sample, sleep=sleep, log=log, now=now).run(index)
    return True
