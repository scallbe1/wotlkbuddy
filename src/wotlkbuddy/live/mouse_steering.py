"""Explicit stationary mouse steering calibration; not an autonomous driver."""
from dataclasses import dataclass
from math import isfinite, pi
from wotlkbuddy.live.control import LiveControlError


@dataclass(frozen=True)
class MouseYaw:
    pixels: int
    radians: float
    radians_per_pixel: float


def measure_mouse_yaw(pixels, *, sample, drag, guard):
    if type(pixels) is not int or not 4 <= abs(pixels) <= 32:
        raise ValueError('Mouse steering probe requires 4..32 horizontal pixels')
    guard()
    before, origin = sample()
    if before.truncated or before.player.dead or before.player.in_combat:
        raise LiveControlError('Mouse steering requires a living stationary player out of combat')
    if not before.player.guid or origin.player_guid.lower() != before.player.guid.lower():
        raise LiveControlError('Mouse steering identity not verified')
    guard()
    drag(pixels, guard=guard)
    guard()
    after, end = sample()
    if (after.truncated or after.player.dead or after.player.in_combat
            or after.player.guid != before.player.guid or end.map_id != origin.map_id
            or end.player_guid.lower() != origin.player_guid.lower()):
        raise LiveControlError('Player identity, map or combat state changed during steering probe')
    if end.position.distance_to(origin.position) > .5:
        raise LiveControlError('Player translated during stationary steering probe')
    delta = (end.facing_rad-origin.facing_rad+pi)%(2*pi)-pi
    if not isfinite(delta) or not .015 <= abs(delta) <= 1.2:
        raise LiveControlError('No reliable bounded yaw response; keep keyboard steering')
    return MouseYaw(pixels, delta, delta/pixels)
