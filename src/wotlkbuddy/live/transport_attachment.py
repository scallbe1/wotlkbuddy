"""Recognize the observed deck coordinate frame without assuming its orientation."""
from math import isfinite
from wotlkbuddy.live.transport_collision import route_region,_heading_error


def attached_region(state,pos,previous):
    ordinary=route_region(pos,state.source_floor)
    if ordinary in ('upper','lower'):
        return ordinary
    # Accept only the local frame within the known deck's footprint, after
    # approaching this exact shaft. Never reinterpret a world-space fall.
    if (previous not in (state.source_floor,'deck') or pos.map_id!=0
            or not all(isfinite(v) for v in (pos.x,pos.y,pos.z,pos.facing_rad))
            or abs(pos.x)>10.5 or abs(pos.y)>3 or abs(pos.z+.464)>.35):
        return 'unknown'
    sign=1 if _heading_error(pos.facing_rad,0)<=.25 else (
        -1 if _heading_error(pos.facing_rad,3.141593)<=.25 else None)
    if sign is None or (state.deck_sign is not None and sign!=state.deck_sign):
        return 'unknown'
    # A reversed frame is only admitted at the source-to-deck transition
    # when already near the center, not from arbitrary transport geometry.
    nominal=-1 if state.source_floor=='upper' else 1
    if previous==state.source_floor and sign!=nominal and (
            abs(pos.x)>3 or abs(pos.y)>1.25 or sign*pos.x>0):
        return 'unknown'
    state.deck_sign=sign
    return 'deck'
