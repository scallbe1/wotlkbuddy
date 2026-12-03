"""Measured route timing and sampled distance; never feeds movement decisions."""
from math import hypot
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES


class RouteMetrics:
    def __init__(self, origin, *, now):
        self.now = now
        self.started = now()
        self.map_id = origin.map_id
        self.guid = origin.player_guid.lower()
        self.last = origin.position
        self.last_at = self.started
        self.yards = 0.
        self.samples = 1
        self.discontinuities = 0
        self.forward_since = None
        self.forward_seconds = 0.
        self.forward_starts = 0
        self.forward_releases = 0

    def observe(self, world):
        if world.map_id != self.map_id or world.player_guid.lower() != self.guid:
            return
        stamp = self.now()
        point = world.position
        distance = hypot(point.x-self.last.x, point.y-self.last.y)
        if distance <= 14*max(0, stamp-self.last_at)+4:
            self.yards += distance
        else:
            self.discontinuities += 1
        self.last, self.last_at = point, stamp
        self.samples += 1

    def key_down(self, scan):
        if scan == _MOVEMENT_SCANCODES['forward'] and self.forward_since is None:
            self.forward_since = self.now()
            self.forward_starts += 1

    def key_up(self, scan):
        if scan == _MOVEMENT_SCANCODES['forward'] and self.forward_since is not None:
            self.forward_seconds += max(0, self.now()-self.forward_since)
            self.forward_since = None
            self.forward_releases += 1

    def wrap(self, sample, fast_observe):
        def observed_sample():
            snap, world = sample()
            self.observe(world)
            return snap, world
        if fast_observe is None:
            return observed_sample, None
        def observed_fast(*args):
            world, hazard = fast_observe(*args)
            self.observe(world)
            return world, hazard
        return observed_sample, observed_fast

    def summary(self):
        elapsed = max(0, self.now()-self.started)
        held = self.forward_seconds
        if self.forward_since is not None:
            held += max(0, self.now()-self.forward_since)
        return {
            'elapsed_seconds': round(elapsed, 2),
            'observed_xy_yards': round(self.yards, 2),
            'effective_yards_per_second': round(self.yards/elapsed, 2) if elapsed else None,
            'forward_held_seconds': round(held, 2),
            'non_forward_seconds': round(max(0,elapsed-held), 2),
            'forward_starts': self.forward_starts,
            'forward_releases': self.forward_releases,
            'forward_releases_per_100_yards': round(100*self.forward_releases/self.yards, 2) if self.yards>=1 else None,
            'position_samples': self.samples,
            'excluded_discontinuities': self.discontinuities,
        }

    def finish(self, notify):
        result = self.summary()
        notify('Route metrics: '+', '.join(f'{key}={value}' for key,value in result.items()))
        return result
