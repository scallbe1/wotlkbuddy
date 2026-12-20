"""Where to read a reveal item so that few creatures come, learned by trying.

Sean (20261220): 'i dont know where only 1 appears'. Nobody has to. The
Cantation of Manifestation reveals every Rift Spawn within 100 yards in line
of sight; the bot cannot see line of sight, only guess it from the navmesh.
So every read is also a measurement: how many came. A point where more than
MAX_REVEALED came is never read from again; one where one or two came is
read from first. The outcomes are kept per character's machine in
~/.wotlkbuddy/capture_reads, so the spot found once is the spot used after.
Points players report (capture_read_spots.tsv) are tried before the
navmesh guesses.
"""
from __future__ import annotations

import csv
import json
import os
from importlib import resources
from pathlib import Path
from time import monotonic, time

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.capture_quests import MAX_REVEALED

SAME_POINT_YARDS = 3.       # outcomes within this distance belong to one point
WATCH_SECONDS = 15.         # revealed creatures counted this long after a read
COUNT_YARDS = 60.           # ... within this distance of him


def store_path(item, map_id, root=None):
    base = Path(root) if root is not None else Path.home() / '.wotlkbuddy' / 'capture_reads'
    return base / f'{int(item)}_{int(map_id)}.json'


def load_outcomes(item, map_id, root=None):
    try:
        raw = json.loads(store_path(item, map_id, root).read_text(encoding='utf-8'))
        return [(Vec3(float(r['x']), float(r['y']), float(r['z'])), int(r['revealed']))
                for r in raw.get('reads', ())]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save_outcome(item, map_id, point, revealed, root=None):
    path = store_path(item, map_id, root)
    reads = [dict(x=p.x, y=p.y, z=p.z, revealed=n) for p, n in load_outcomes(item, map_id, root)
             if p.distance_to(point) > SAME_POINT_YARDS or n > MAX_REVEALED]
    reads.append(dict(x=point.x, y=point.y, z=point.z, revealed=int(revealed), when=time()))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'reads': reads}, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def reported_spots(item, map_id):
    text = resources.files('wotlkbuddy.questing').joinpath('capture_read_spots.tsv').read_text('utf-8')
    rows = csv.reader((l for l in text.splitlines() if l and not l.startswith('#')), delimiter='\t')
    return [Vec3(float(r[2]), float(r[3]), float(r[4])) for r in rows
            if int(r[0]) == int(item) and int(r[1]) == int(map_id)]


def verdict(point, outcomes):
    """'bad' when more than MAX_REVEALED ever came here, 'good' when one or two did, else None."""
    near = [n for p, n in outcomes if p.distance_to(point) <= SAME_POINT_YARDS]
    if any(n > MAX_REVEALED for n in near):
        return 'bad'
    if any(1 <= n <= MAX_REVEALED for n in near):
        return 'good'
    return None


def merge_reading(reading, spawns, candidates, outcomes):
    """spot -> read point: proven points first, then reported ones, then navmesh guesses; never a bad one."""
    result = {spot: point for spot, point in reading.items() if verdict(point, outcomes) != 'bad'}
    proven = [p for p, n in outcomes if 1 <= n <= MAX_REVEALED and verdict(p, outcomes) == 'good']
    taken = set()
    for point in [c for c in candidates if verdict(c, outcomes) is None] + proven:
        free = [s for s in spawns if s not in taken] or spawns
        if not free:
            break
        # Each point its own spot (the nearest one still free), so two
        # nearby points are both tried rather than one replacing the other.
        spot = min(free, key=lambda s: s.distance_to(point))
        taken.add(spot)
        result[spot] = point
    return result


class ReadLearning:
    """Wraps the capture primitives: notes each read and counts what came."""

    def __init__(self, rule, map_id, log, root=None, now=monotonic):
        self.rule, self.map_id, self.log, self.root, self.now = rule, map_id, log, root, now
        self.point, self.started, self.most = None, 0., 0

    def planner(self, plan, nav):
        def read_points(spawns):
            reading = plan(spawns)
            outcomes = load_outcomes(self.rule.item, self.map_id, self.root)
            candidates = []
            for hint in reported_spots(self.rule.item, self.map_id):
                try:
                    point = nav.nearest_point(self.map_id, hint) if nav is not None else hint
                except (OSError, RuntimeError, ValueError, TimeoutError):
                    point = None
                if point is not None and point.distance_to(hint) <= 8:
                    candidates.append(point)
            merged = merge_reading(reading, list(spawns), candidates, outcomes)
            good = sum(1 for p in merged.values() if verdict(p, outcomes) == 'good')
            bad = sum(1 for p, n in outcomes if n > MAX_REVEALED)
            self.log(f'Capture quest: {len(merged)} read points ({good} proven to bring one or two, '
                     f'{len(candidates)} reported by players); {bad} earlier read points brought more and are avoided')
            return merged
        return read_points

    def use_item(self, use, position, cap):
        def wrapped(item):
            if item == self.rule.reveal_item:
                self.point, self.started, self.most = position(cap()).position, self.now(), 0
            return use(item)
        return wrapped

    def census(self, census):
        def wrapped(state, where):
            mobs = census(state, where)
            if self.point is not None and self.now() - self.started <= WATCH_SECONDS:
                came = sum(1 for m in mobs if m.entry == self.rule.target and m.health
                           and m.position.distance_to(where.position) <= COUNT_YARDS)
                if came > self.most:
                    self.most = came
                    save_outcome(self.rule.item, self.map_id, self.point, came, self.root)
                    self.log(f'Capture quest: {came} {self.rule.target_name}(s) came to the read at '
                             f'({self.point.x:.0f}, {self.point.y:.0f})'
                             + ('; this point is remembered as one to avoid' if came > MAX_REVEALED
                                else '; this point is remembered as a good one'))
            return mobs
        return wrapped
