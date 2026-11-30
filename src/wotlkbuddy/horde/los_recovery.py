"""Bounded Detour recovery when a ranged target has no confirmed damage.

A spell range check is NOT a line-of-sight check. In caves the direct segment
to a mob often crosses rock even though a walkable route bends around it.
Choose a point *on* the verified Detour route, with a substantial stand-off.
Never infer that movement alone guarantees LOS: combat must recheck damage.
"""
from __future__ import annotations

from math import atan2, cos, hypot, isfinite, pi, sin

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.navigation.realm_mesh import firing_perch_risky


def detour_firing_approach(nav, *, map_id: int, player: Vec3,
                           target: Vec3, attempt: int,
                           max_route_yards: float = 45.0
                           ) -> tuple[Vec3, ...] | None:
    """Find a short path around cave geometry to a new ranged firing position.

    Only existing Detour waypoints are used. A short straight-line movement
    to the target is never substituted when the navmesh declines a route.
    Return None for partial paths, questionable heights, excessive detours,
    insufficient improvement, or a waypoint too close to the mob.
    """
    if attempt not in (0, 1) or not 0 <= map_id <= 9999:
        raise ValueError('Invalid LOS recovery attempt or map')
    initial = hypot(player.x-target.x, player.y-target.y)
    if (not all(isfinite(v) for v in
                (player.x, player.y, player.z, target.x, target.y, target.z))
            or not 5.5 <= initial <= 42.0
            or abs(player.z-target.z) > 6.0):
        return None
    try:
        raw = nav.find_path(map_id, player, target)
        # A mob wandering inside a house leaves Detour with a partial path
        # that ends at the door. Validate the geometry that exists, then let
        # the firing window below judge whether that end is a usable perch.
        anchor = raw[-1] if raw else target
        # Expand only real Detour segments for controlled stopping positions.
        path = validate_nav_path(raw, player, anchor,
                                 max_distance=65.0, max_step=5.0)
    except (LiveControlError, RuntimeError, OSError, ValueError, TimeoutError):
        return None
    # Recast/Detour corners alone do not prove a safe human-walkable leg.
    # Validate every selected segment; if the route returns a straight edge
    # through rock, do NOT issue any keyboard movement.
    clearance = getattr(nav, 'segment_clear', None)
    if not callable(clearance):
        return None
    # Demand measurable progress toward the same GUID, leaving spell-casting
    # distance. An initial bend *away* from the creature is permitted. The
    # far bound is 18y, not melee range: a target inside a building is hit
    # through its doorway from a perch the navmesh can actually reach.
    reduction = 2.5 if attempt == 0 else 4.0
    desired = max(7.5, min(18.0, initial-reduction))
    accumulated = 0.0
    for i in range(1, len(path)):
        a, point = path[i-1], path[i]
        accumulated += a.distance_to(point)
        if accumulated > max_route_yards:
            break
        try:
            if not clearance(map_id, a, point):
                return None
        except (RuntimeError, OSError, ValueError, TimeoutError):
            return None
        distance = hypot(point.x-target.x, point.y-target.y)
        if (accumulated >= 2.0 and 6.0 <= distance <= desired
                and distance <= initial-reduction
                and abs(point.z-target.z) <= 6.0
                and abs(point.z-player.z) <= 6.0
                and not firing_perch_risky(map_id,point)):
            return tuple(path[:i+1])
    return None


def orbit_firing_position(nav, *, map_id: int, player: Vec3,
                          target: Vec3, attempt: int,
                          ring_yards: float = 14.0,
                          max_route_yards: float = 55.0
                          ) -> tuple[Vec3, ...] | None:
    """Route completely around a building to a ring point with a firing line.

    A target standing inside a house gives Detour only a partial path that
    stubs against the near wall, so the route toward it is not trusted here.
    Instead sample a ring point around the structure — left first, then
    right, the way a player flanks to find a doorway — and require a
    complete navmesh route to that point. Reaching the point is not LOS:
    combat must still verify damage.
    """
    if attempt not in (0, 1) or not 0 <= map_id <= 9999:
        raise ValueError('Invalid orbit attempt or map')
    nearest = getattr(nav, 'nearest_point', None)
    clearance = getattr(nav, 'segment_clear', None)
    if not callable(nearest) or not callable(clearance):
        return None
    heading = atan2(player.y-target.y, player.x-target.x)
    # Rotating the target->player vector clockwise points at the player's
    # left flank, so attempt 0 circles left (the observed doorway side)
    # and attempt 1 falls back to the right flank.
    angle = heading + (-pi/2 if attempt == 0 else pi/2)
    desired = Vec3(target.x+ring_yards*cos(angle),
                   target.y+ring_yards*sin(angle), target.z)
    try:
        point = nearest(map_id, desired)
        if (not isinstance(point, Vec3)
                or not all(isfinite(v) for v in (point.x, point.y, point.z))
                or point.distance_to(desired) > 5.0):
            return None
        distance = hypot(point.x-target.x, point.y-target.y)
        if not 6.0 <= distance <= 22.0 or abs(point.z-target.z) > 6.0:
            return None
        if firing_perch_risky(map_id,point):
            return None
        raw = nav.find_path(map_id, player, point)
        if not raw or raw[-1].distance_to(point) > 3.0:
            return None
        legs = validate_nav_path(raw, player, point,
                                 max_distance=max_route_yards, max_step=5.0)
        for a, b in zip(legs, legs[1:]):
            if not clearance(map_id, a, b):
                return None
    except (LiveControlError, RuntimeError, OSError, ValueError, TimeoutError):
        return None
    return tuple(legs)
