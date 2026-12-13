"""Execute one validated waypoint with measured movement and bounded recovery."""
from __future__ import annotations

from math import atan2, pi

from wotlkbuddy.live.control import LiveControlError, MovementInterrupted, TurnInterrupted
from wotlkbuddy.live.geometry import distance_xy as _distance_xy, wrap_angle as _angle


# A live-vs-mesh z disagreement is treated as a floor change unless the
# player is essentially on the waypoint in XY and the disagreement fits
# inside one floor's height. On a steep hillside the client follows the
# terrain surface while the coarse navmesh leg interpolates between its
# endpoints, so the two legitimately disagree there; a real floor change
# at the same XY sits a full story-height (9+ yards) away.
HEIGHT_FLOOR_BASE = 5.0
HEIGHT_SLOPE_ACCEPT_YARDS = 2.5
HEIGHT_SLOPE_Z_LIMIT = 7.0

def height_floor_exceeded(dxy, dz, base=HEIGHT_FLOOR_BASE, *, map_id=None, live=None, target=None):
    if dz <= base:
        return False
    same = same_mesh_surface(map_id, live, target)
    if same is not None:
        return not same
    return not (dxy <= HEIGHT_SLOPE_ACCEPT_YARDS and dz <= HEIGHT_SLOPE_Z_LIMIT)


def same_mesh_surface(map_id, live, target):
    """Whether the player stands on the surface the waypoint lies on; None if unknown.

    Detour's path corners lie on the coarse polygons, not the detail mesh,
    so on a hillside a corner can float yards above the ground (live
    20261213-031527 at (677.5,1399.5): corner z=80.7, the only walkable
    surface there z=72.2, player z=72.3). The detail mesh at the corner's
    XY says which floor each height belongs to: the same nearest surface
    is the same floor; different ones are a real floor change (a bridge,
    a cave under a hill).
    """
    if map_id is None or live is None or target is None:
        return None
    from wotlkbuddy.navigation.realm_mesh import default_mesh_atlas
    atlas = default_mesh_atlas()
    heights = atlas.heights(map_id, target.x, target.y) if atlas is not None else None
    if not heights:
        return None
    nearest = lambda z: min(heights, key=lambda h: abs(h-z))
    return nearest(live.z) == nearest(target.z)

def corner_arrival_yards(path,index,default,*,ghost_only=False,log=lambda _:None):
    """Keep measured arrival tight at short, sharply angled mesh corners."""
    if ghost_only or default<=.8 or not 0<index<len(path)-1:
        return default
    a,b,c=path[index-1:index+2]
    incoming=_distance_xy(a,b)
    outgoing=_distance_xy(b,c)
    if min(incoming,outgoing)<.05 or min(incoming,outgoing)>8:
        return default
    bend=abs(_angle(atan2(c.y-b.y,c.x-b.x)-atan2(b.y-a.y,b.x-a.x)))
    if bend<pi/6:
        return default
    log(f'Precise corner {index}: {bend*180/pi:.0f} degree turn; arrival radius 0.8y')
    return .8


def forward_hold_duration(distance, arrival, *, cautious, ghost_only,
                          continuous_forward, has_threat_scan):
    """Keep exact approaches conservative; use longer holds on clear legs."""
    precise = cautious or arrival < 1.0
    minimum = .10 if ghost_only else (.08 if arrival < 1.0 else .18)
    if precise:
        cap = .25
    elif continuous_forward:
        cap = .85 if has_threat_scan else 1.2
    else:
        cap = .45
    fraction = .90 if continuous_forward and has_threat_scan and not precise and not ghost_only else .75
    return min(cap, max(minimum, fraction*(distance-arrival)/(11. if ghost_only else 8.)))


def execute_waypoint(state, waypoint, *, index, waypoint_count, arrival_yards,
                     guard, turn_rate, right_sign, pulse, sample, checked, cautious,
                     on_threat, continuous_forward, ghost_only, fast_observe,
                     smooth_forward, recover_collision, replan_path,
                     recover_around_wall, breadcrumbs):
    """Return True on a replacement route; otherwise finish the current leg."""
    count = 0
    stalls = 0
    prev_distance = _distance_xy(state.world.position, waypoint)
    while _distance_xy(state.world.position, waypoint) > arrival_yards:
        guard()
        if count >= 70:
            raise MovementInterrupted(f'Waypoint {index} stalled (70 pulses)')
        # A vertical-only or unreachable waypoint isn't a reason to
        # walk indefinitely; avoid confusing Z with horizontal arrival.
        dxy = _distance_xy(state.world.position, waypoint)
        if dxy <= arrival_yards and height_floor_exceeded(dxy, abs(state.world.z - waypoint.z),
                map_id=getattr(state.world,'map_id',None), live=state.world, target=waypoint):
            raise LiveControlError('Waypoint reached in 2D but wrong height/floor')
        desired = atan2(waypoint.y - state.world.y, waypoint.x - state.world.x)
        delta = _angle(desired - state.world.facing_rad)
        before = state.world
        if abs(delta) > 0.24:
            duration = min(1.2, max(0.06, abs(delta) / turn_rate * 0.95))
            key = 'turn-right' if delta * right_sign > 0 else 'turn-left'
            pulse(key, duration)
            state.turns += 1
            released = sample()
            state.current, state.world = checked(observation=released)
            # A living player can slide off a ledge even with W released.
            # Do not backtrack blindly across the elevation change. Hand the
            # caller the measured landing position and require a fresh route.
            if not ghost_only and before.z-released[1].z>1.5:
                raise LiveControlError(
                    f'Terrain drop during turn ({before.z:.2f} -> {released[1].z:.2f}); '
                    'fresh Detour replan required')
            delta_actual = _angle(released[1].facing_rad - before.facing_rad)
            if abs(delta_actual) < 0.035 or delta_actual * delta < -0.025:
                raise TurnInterrupted('Turn key did not rotate toward waypoint')
            if _distance_xy(before.position, released[1].position) > 2:
                if ghost_only and recover_collision('terrain slide during ghost turn'):
                    return True
                raise MovementInterrupted('Unexpected player displacement during turn')
        else:
            # Smooth, distance-dependent forward holds reduce the
            # start/stop jitter caused by fixed 0.20 s taps on every
            # Detour waypoint. Never change the validated path or
            # skip safety checks: pulse() checks focus/Escape every
            # 40 ms, checked() observes combat and live position after
            # each hold, and short waypoint approaches use short holds.
            #
            # Use a conservative observed walking speed budget of
            # 8 yards/s and stop with a safety margin; this does NOT
            # assume the player will move exactly that far.
            forward_duration = forward_hold_duration(
                dxy,arrival_yards,cautious=cautious,ghost_only=ghost_only,
                continuous_forward=continuous_forward,has_threat_scan=on_threat is not None)
            burst=None
            if (continuous_forward and not cautious and not ghost_only and
                    fast_observe is not None and dxy>5 and abs(delta)<=.24):
                burst=smooth_forward(before,waypoint,state.current)
            if burst is None:
                held=pulse('forward',forward_duration)
                interrupted=False
            else:
                held,interrupted,steering=burst
                state.turns+=steering
            state.moves += 1
            # Measure immediately after releasing W, BEFORE the
            # reactive handler or proactive scan can alter position.
            # checked() can reuse the identical live observation and
            # still run normal combat, identity and quest guards.
            released = sample()
            state.current, state.world = checked(observation=released,force_scan=interrupted)
            moved_to = released[1]
            displacement = _distance_xy(before.position, moved_to.position)
            # This bound is tied to the actual key-down interval,
            # rather than a hardcoded 12 yards regardless of timing.
            # 11 yd/s is above normal unmounted running speed; the
            # additional 2 yards cover polling/snapshot jitter.
            allowed = max(4.0, (14.0 if ghost_only else 11.0) * held + 2.0)
            if displacement > allowed:
                raise LiveControlError(
                    'Implausible world jump during forward movement: '
                    f'{displacement:.2f}y in {held:.2f}s of W '
                    f'(limit {allowed:.2f}y; '
                    f'from {before.x:.2f},{before.y:.2f} '
                    f'to {moved_to.x:.2f},{moved_to.y:.2f}; '
                    f'waypoint {index}/{waypoint_count})')
            stalls = stalls + 1 if displacement < 0.15 else 0
            if stalls >= 4:
                if recover_collision('no forward progress'):
                    return True
                if replan_path is None and recover_around_wall(waypoint):
                    stalls = 0
                    prev_distance = _distance_xy(state.world.position, waypoint)
                    count += 1
                    continue
                raise MovementInterrupted('No forward progress: local obstacle recovery failed or disabled')
            if displacement > 0.2:
                forward_angle = atan2(moved_to.y-before.y,
                                      moved_to.x-before.x)
                if abs(_angle(forward_angle - before.facing_rad)) > 0.85:
                    if recover_collision('wall slide: measured movement disagrees with facing'):
                        return True
                    raise MovementInterrupted('Measured movement disagrees with client facing')
                if _distance_xy(state.world.position,breadcrumbs[-1])>=.5:
                    breadcrumbs.append(state.world.position)
                    del breadcrumbs[:-24]
        count += 1
        distance = _distance_xy(state.world.position, waypoint)
        if distance > prev_distance + 1.0:
            if recover_collision(f'movement diverged from waypoint {index}'):
                return True
            raise MovementInterrupted(f'Movement diverged from waypoint {index}')
        prev_distance = distance
    return False
