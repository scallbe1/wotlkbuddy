"""Bounded continuous forward movement using passive position observations."""
from __future__ import annotations

from math import atan2

from wotlkbuddy.live.control import LiveControlError, _MOVEMENT_SCANCODES
from wotlkbuddy.live.travel_lookahead import corner_aim
from wotlkbuddy.live.geometry import distance_xy as _distance_xy, wrap_angle as _angle


def smooth_forward(before, waypoint, snapshot, *, guard, fast_observe,
                   expected_map_id, guid, now, travel_input, arrival_yards,
                   right_sign, turn_rate, sleep):
    """Bounded W hold with cheap position/hazard observations only.

    No screenshots, chat, combat callbacks or navmesh RPC while W is down.
    A full addon sample is still required after every burst.
    """
    guard()
    try:
        measured, hazard = fast_observe(snapshot, 35.)
    except (OSError, ValueError, RuntimeError):
        return None
    if hazard or measured.position.distance_to(before.position)>1.2:
        return None
    if measured.map_id!=expected_map_id or measured.player_guid.lower()!=guid.lower():
        raise LiveControlError('Fast movement observation changed map or identity')
    scan=_MOVEMENT_SCANCODES['forward']
    began=now()
    last=measured
    last_distance=_distance_xy(measured.position,waypoint)
    last_moving=began
    turn_key=None
    turn_end=0.
    next_observation=began
    interrupted=False
    steering=0
    travel_input.key_down(scan)
    try:
        for _ in range(300):
            if now()-began>=6.0:
                break
            guard()
            t=now()
            if turn_key is not None and t>=turn_end:
                travel_input.key_up(turn_key)
                turn_key=None
            if t>=next_observation:
                # Local read-only observation. Unknown or slow reads
                # terminate the burst rather than extending blind travel.
                measured,hazard=fast_observe(snapshot,35.)
                guard()
                if (measured.map_id!=expected_map_id or
                        measured.player_guid.lower()!=guid.lower()):
                    raise LiveControlError('Fast movement observation changed map or identity')
                if hazard:
                    interrupted=True
                    break
                if (abs(measured.z-last.z)>2.5 or
                        _distance_xy(measured.position,before.position)>11*(now()-began)+2):
                    raise LiveControlError('Implausible movement during continuous W')
                # Watchdogs keep the long hold safe: release W within
                # 0.6 s of losing ground, and on any measured drift
                # away from the waypoint, so the caller recovers as it
                # did after every short burst before.
                if _distance_xy(measured.position,last.position)>.12:
                    last_moving=now()
                elif now()-last_moving>.6:
                    interrupted=True
                    break
                distance=_distance_xy(measured.position,waypoint)
                if distance>last_distance+1.2:
                    interrupted=True
                    break
                last_distance=distance
                if distance<=arrival_yards+0.8:
                    break
                heading=atan2(waypoint.y-measured.y,waypoint.x-measured.x)
                error=_angle(heading-measured.facing_rad)
                if abs(error)>.35:
                    break  # sharp corner: stop and use measured stationary turn
                if turn_key is None and .10<abs(error)<=.35 and distance>4:
                    turn_key=_MOVEMENT_SCANCODES['turn-right' if error*right_sign>0 else 'turn-left']
                    travel_input.key_down(turn_key)
                    turn_end=now()+min(.09,max(.035,abs(error)/turn_rate*.65))
                    steering+=1
                last=measured
                next_observation=now()+.12
            sleep(.03)
    except (OSError, ValueError, RuntimeError) as exc:
        if isinstance(exc,LiveControlError):
            raise
        raise LiveControlError(f'Fast movement observation failed: {exc}') from exc
    finally:
        try:
            if turn_key is not None:
                travel_input.key_up(turn_key)
        finally:
            travel_input.key_up(scan)
    guard()
    return now()-began,interrupted,steering


# A living character keeps W held through bends up to this many radians
# (about 57 degrees), turning as he runs; sharper corners stop and turn.
# Live: 2.3 yards a second over 46 minutes of travel, W held only a third
# of the time, when every bend over 0.3 radians stopped to pulse-turn.
TURN_WHILE_RUNNING=1.0
# Ghosts move faster, so keep more margin for tight bends.
GHOST_TURN_LIMIT = .70
# Longest single held-W stretch before a full checked observation.
BURST_SECONDS=20.


def _same_body(pos, expected_map_id, guid):
    if pos.map_id!=expected_map_id or pos.player_guid.lower()!=guid.lower():
        raise LiveControlError('Fast ghost observation changed map or identity')


def _after_leap(leap, pos, waypoints, index):
    """(the place to steer for first, or None; the position and waypoint after a Blink, or None)."""
    got=leap(pos,waypoints,index) if leap else None
    return (None,got) if type(got) is tuple else (got,None)


def ghost_route_burst(before, waypoints, index, snapshot, *, guard, fast_observe,
                      expected_map_id, guid, now, travel_input, arrival_yards,
                      right_sign, turn_rate, sleep, living=False, leap=None):
    """Follow consecutive mesh legs with W held across gentle corners.

    Ghosts do not need hostile scans. Stop at sharp corners, stalled movement,
    floor changes, or the final approach. Return the next unreached index and
    measured progress; the caller reads everything after release. leap: InStride.
    """
    from wotlkbuddy.live.travel_waypoint import corner_arrival_yards, height_floor_exceeded
    from wotlkbuddy.navigation.realm_terrain import terrain_caution
    guard()
    try:
        pos,hazard=fast_observe(snapshot,35.)
    except (OSError,ValueError,RuntimeError) as exc:
        raise LiveControlError(f'Fast ghost position unavailable: {exc}') from exc
    _same_body(pos,expected_map_id,guid)
    if living and hazard:
        return index,0,'passive hazard'
    if pos.position.distance_to(before.position)>1.5:
        return None
    target=waypoints[index]
    error=_angle(atan2(target.y-pos.y,target.x-pos.x)-pos.facing_rad)
    turn_limit = TURN_WHILE_RUNNING if living else GHOST_TURN_LIMIT
    if abs(error)>turn_limit or _distance_xy(pos.position,target)<=arrival_yards:
        return None
    scan=_MOVEMENT_SCANCODES['forward']
    started=now()
    last=pos
    last_moving=started
    last_distance=_distance_xy(pos.position,target)
    turn_key,turn_end,next_read=None,0.,started
    steering,reason=0,''
    travel_input.key_down(scan)
    try:
        for _ in range(400 if living else 700):
            guard()
            t=now()
            if t-started>=BURST_SECONDS:
                break
            if turn_key is not None and t>=turn_end:
                travel_input.key_up(turn_key)
                turn_key=None
            if t>=next_read:
                pos,hazard=fast_observe(snapshot,35.)
                guard()
                _same_body(pos,expected_map_id,guid)
                if living and hazard:
                    reason='passive hazard'
                    break
                if _distance_xy(before.position,pos.position)>(11 if living else 14)*(now()-started)+2+(leap.yards if leap else 0):
                    raise LiveControlError('Implausible world jump during continuous ghost movement')
                if abs(pos.z-last.z)>3:
                    reason='ghost terrain slide during continuous movement'
                    break
                if _distance_xy(pos.position,last.position)>.12:
                    last_moving=now()
                elif now()-last_moving>.6:
                    reason='no forward progress during continuous ghost movement'
                    break
                distance=_distance_xy(pos.position,target)
                tolerance=arrival_yards
                if living:
                    tolerance=corner_arrival_yards(waypoints,index,arrival_yards)
                if distance<=tolerance+.35:
                    if height_floor_exceeded(distance,abs(pos.z-target.z),map_id=getattr(pos,'map_id',None),live=pos,target=target):
                        reason='ghost waypoint height/floor mismatch'
                        break
                    if index==len(waypoints)-1:
                        # The ordinary waypoint loop finishes the exact final
                        # arrival if we stopped a fraction early.
                        if distance<=tolerance:
                            index+=1
                        break
                    if distance<=tolerance:
                        index+=1
                        target=waypoints[index]
                        if living:
                            if terrain_caution(pos,target):
                                # Release W at the boundary of the risky leg;
                                # the next outer iteration uses short pulses.
                                break
                        last_distance=_distance_xy(pos.position,target)
                distance=_distance_xy(pos.position,target)
                if distance>last_distance+1.2:
                    reason='ghost movement diverged from waypoint'
                    break
                last_distance=distance
                steer,leapt=_after_leap(turn_key is None and leap,pos,waypoints,index)
                if leapt:
                    last,index=leapt
                    target,last_moving=waypoints[index],now()
                    last_distance=_distance_xy(last.position,target)
                    continue
                if leap and leap.failed:
                    break       # a full reading tells whether it was cast
                aim=steer or corner_aim(waypoints,index,pos.position,tolerance)
                error=_angle(atan2(aim.y-pos.y,aim.x-pos.x)-pos.facing_rad)
                if abs(error)>turn_limit:
                    break
                if turn_key is None and abs(error)>.075:
                    turn_key=_MOVEMENT_SCANCODES['turn-right' if error*right_sign>0 else 'turn-left']
                    travel_input.key_down(turn_key)
                    turn_end=now()+min(((.40 if abs(error)>.30 else .14) if living else .09),max(.035,abs(error)/turn_rate*(.90 if living else .70)))
                    steering+=1
                last=pos
                next_read=now()+(.09 if living else .06)
            sleep(.03)
    except (OSError,ValueError,RuntimeError) as exc:
        if isinstance(exc,LiveControlError):
            raise
        raise LiveControlError(f'Fast ghost position unavailable: {exc}') from exc
    finally:
        try:
            if turn_key is not None:
                travel_input.key_up(turn_key)
        finally:
            travel_input.key_up(scan)
    guard()
    return index,steering,reason
