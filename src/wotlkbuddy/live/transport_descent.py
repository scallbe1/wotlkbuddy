"""Bidirectional collision-synchronized elevator travel: board, center, ride, exit.

The player position becomes platform-relative on attachment. It cannot tell
us platform elevation. Use a measured source-door release as a provisional
DBC phase reference; never infer arrival from a local Z or boarding alone.
"""
from dataclasses import dataclass
import time

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.transport_animation import OPEN_WINDOWS, PhaseEstimate, nominal_open_window
from wotlkbuddy.live.transport_collision import (
    FORWARD, LEFT, RIGHT, next_key, route_region,
)

BACK = 0x1F
GATES = {'upper': (280.5, 281.25, 279.5),
         'lower': (-304.6, -303.85, -306.0)}


@dataclass
class Descent:
    """Shared ride state (legacy name retained for existing imports)."""
    phase_at: float | None = None
    uncertainty_ms: float = 0.
    quiet_since: float | None = None
    quiet_y: float = 0.
    quiet_at: float = 0.
    retreating: bool = False
    riding: bool = False
    exiting: bool = False
    exit_until: float = 0.
    source_floor: str = 'upper'
    deck_sign: int | None = None

    @property
    def destination(self):
        return 'lower' if self.source_floor == 'upper' else 'upper'

    def progress(self, pos):
        return pos.y if self.source_floor == 'upper' else -pos.y

    def steer_world(self, pos, held):
        offset = pos.x-1596.15
        if abs(offset) > (.25 if held in (LEFT, RIGHT) else .50):
            return RIGHT if (offset < 0) == (self.source_floor == 'upper') else LEFT
        return FORWARD

    def clear_probe(self):
        self.quiet_since = None

    def observe_gate(self, pos, now, held):
        """Only a sustained stop followed by motion can synchronize a cycle."""
        if held != FORWARD or abs(pos.x-1596.15) > .5:
            self.clear_probe()
            return
        progress = self.progress(pos)
        lo, hi, _ = GATES[self.source_floor]
        if self.quiet_since is None:
            if lo <= progress <= hi:
                self.quiet_since, self.quiet_y, self.quiet_at = now, progress, now
            return
        delta = progress-self.quiet_y
        gap = now-self.quiet_at
        if abs(delta) <= .08:
            self.quiet_at = now
        elif (delta >= .12 and self.quiet_at-self.quiet_since >= .30
              and 0 < gap <= .35):
            self.phase_at = (now+self.quiet_at)/2
            # Door interpolation, collision release and sample jitter are
            # not an independently measured platform clock.
            self.uncertainty_ms = 650+gap*500
            self.clear_probe()
        elif delta < -.08 or gap > .35 or self.quiet_at-self.quiet_since < .30:
            self.clear_probe()

    def source_key(self, pos, now, held):
        correction = self.steer_world(pos, held)
        _, gate, reset = GATES[self.source_floor]
        progress = self.progress(pos)
        if correction != FORWARD:
            self.clear_probe()
            return correction
        if self.retreating:
            self.clear_probe()
            if progress > reset:
                return BACK
            self.retreating = False
        if self.phase_at is None:
            self.observe_gate(pos, now, held)
            if self.phase_at is None and progress > gate:
                # Door was already open; back off on the stationary approach
                # and acquire a real closed-to-open collision transition.
                self.retreating = True
                self.clear_probe()
                return BACK
        return FORWARD

    def phase(self, now):
        if self.phase_at is None or now < self.phase_at:
            return None
        age_ms = (now-self.phase_at)*1000
        return PhaseEstimate(OPEN_WINDOWS[self.source_floor][0]+age_ms,
                             self.uncertainty_ms+age_ms*.01)

    def classify(self,pos,previous):
        from wotlkbuddy.live.transport_attachment import attached_region
        return attached_region(self,pos,previous)

    def deck_key(self, pos, now, held):
        """Stay at the center with all keys released until an exit fits."""
        sign=self.deck_sign or (-1 if self.source_floor=='upper' else 1)
        if self.exiting:
            if now >= self.exit_until:
                return None, 'exit_window_expired'
            return next_key(pos, 'deck', correcting=held in (LEFT, RIGHT),
                            source_floor='lower' if sign>0 else 'upper'), None
        if abs(pos.y) > (.25 if held in (LEFT, RIGHT) else .5):
            right = (pos.y > 0) == (sign>0)
            return (RIGHT if right else LEFT), None
        ahead = sign*pos.x
        if ahead < -.65:
            return FORWARD, None
        if ahead > .65:
            return BACK, None
        self.riding = True
        phase = self.phase(now)
        if phase is None:
            return None, 'ride_phase_unavailable'
        # Upper exit is shorter and has a narrower stationary window.
        slack = .65 if self.destination == 'lower' else .25
        crossing = (11.5-ahead)/7+slack
        if nominal_open_window(self.destination, phase, crossing_ms=crossing*1000,
                               margin_ms=350):
            self.exiting = True
            self.exit_until = now+crossing
            return FORWARD, 'exit_window_ready'
        return None, None


def change_key(keyboard, held, key):
    if key != held:
        if held is not None:
            keyboard.key_up(held)
        if key is not None:
            keyboard.key_down(key)
    return key


def descent_step(state, pos, region, observed, now, held, emit):
    """One guarded movement decision; never walk off an unsynchronized deck."""
    source, dest = state.source_floor, state.destination
    allowed = {source: (source, 'deck'), 'deck': ('deck', dest), dest: (dest,)}
    if observed not in allowed[region] or (observed == dest and not state.exiting):
        return None, 'collision_route_unexpected_position'
    if observed != region:
        emit('boarded_transport' if observed == 'deck' else f'reached_{dest}',
             **pos.to_dict())
    if observed == source:
        previous = state.phase_at
        key = state.source_key(pos, now, held)
        if previous is None and state.phase_at is not None:
            emit(f'{source}_door_release', uncertainty_ms=state.uncertainty_ms,
                 **pos.to_dict())
        return key, None
    if observed == dest:
        clear = pos.y >= 305 if dest == 'lower' else pos.y <= 280.8
        if clear:
            return None, f'exited_{dest}'
        return state.steer_world(pos, held), None
    was_riding = state.riding
    key, event = state.deck_key(pos, now, held)
    if state.riding and not was_riding:
        emit('deck_centered', **pos.to_dict())
    if event == 'exit_window_ready':
        emit(event, **pos.to_dict())
        return key, None
    return key, event


def traverse_descent(*, keyboard, read_position, grab, guard, owner, emit, seconds,
                     source_floor='upper'):
    """Shared bidirectional trip using the existing read-only guards."""
    deadline = time.monotonic()+seconds
    pos = read_position()
    region = route_region(pos, source_floor)
    if region != source_floor:
        emit('collision_route_start_invalid', **pos.to_dict())
        return
    state, held = Descent(source_floor=source_floor), None
    last_check = last_report = float('-inf')
    emit('collision_traversal_started', **pos.to_dict())
    try:
        while time.monotonic() < deadline:
            if keyboard.emergency_stop_requested() or not keyboard.wow_is_foreground():
                raise LiveControlError('Traversal aborted: focus or Escape')
            now = time.monotonic()
            if now-last_check >= .20:
                _, snap, _, _ = grab()
                guard(snap, owner)
                last_check = time.monotonic()
                if last_check >= deadline:
                    break
            pos = read_position()
            now = time.monotonic()
            observed = state.classify(pos,region)
            key, terminal = descent_step(state, pos, region, observed, now, held, emit)
            held = change_key(keyboard, held, key)
            if terminal:
                emit(terminal, previous_region=region, **pos.to_dict())
                return
            region = observed
            if now-last_report >= 2:
                emit('collision_progress', region=region, key=key,
                     riding=state.riding, exiting=state.exiting, **pos.to_dict())
                last_report = now
            time.sleep(.035)
        emit('collision_route_timeout', region=region, **pos.to_dict())
    finally:
        if held is not None:
            keyboard.key_up(held)
