"""Verified firing-position recovery for an exact quest target."""
from __future__ import annotations

from math import hypot

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_position import WorldPositionError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.navigation.realm_mesh import firing_perch_risky
from wotlkbuddy.questing.ranged_pull import short_path_clear
from wotlkbuddy.questing.geometry_firing_route import local_collision_route, static_visibility_hint


def plan_firing_route(*, nav, player_pos, mob_pos, dx, dy, old_distance, attempt, log,
                      prefer_close=False, cancelled=lambda:False):
    """Prefer a measured doorway route where static geometry is available."""
    from wotlkbuddy.questing.los_recovery import detour_firing_approach, orbit_firing_position
    if old_distance >= 8:
        status,path=local_collision_route(nav,player_pos.map_id,player_pos.position,
                                          mob_pos,cancelled=cancelled)
        if path:
            log('Static VMAP wall detected; verified a native route to visible firing access')
            return path,False,0.
        if status not in ('unknown','already_clear'):
            log(f'Static VMAP wall detected; firing access: {status}; no blind wall approach')
            return None,False,0.
    if old_distance < 8:
        path=diagonal_firing_step(nav,player_pos,mob_pos,dx,dy,old_distance,attempt=attempt)
        return (path,True,player_pos.position.distance_to(path[-1])) if path else (None,False,0.)
    if prefer_close and attempt == 0:
        path = detour_firing_approach(nav, map_id=player_pos.map_id,
            player=player_pos.position, target=mob_pos, attempt=0, max_route_yards=20.)
        if path:
            return path, False, 0.
    if attempt == 1 and prefer_close:
        path = diagonal_firing_step(nav, player_pos, mob_pos, dx, dy, old_distance)
        if path:
            return path, True, player_pos.position.distance_to(path[-1])
    short_step = min(2.8 if attempt == 0 else 2.0,
                     old_distance-4.5)
    legs = None
    short_route = False
    if short_step >= 1.5:
        destination = Vec3(
            player_pos.x+dx/old_distance*short_step,
            player_pos.y+dy/old_distance*short_step,
            player_pos.z+(mob_pos.z-player_pos.z)*short_step/old_distance)
        try:
            if short_path_clear(nav,player_pos.map_id,(player_pos.position,destination)):
                straight = nav.find_path(
                    player_pos.map_id,player_pos.position,destination)
                candidate = validate_nav_path(
                    straight, player_pos.position,destination,max_distance=10)
                length = sum(a.distance_to(b)
                             for a,b in zip(candidate,candidate[1:]))
                if length <= 5.5 and not firing_perch_risky(player_pos.map_id,candidate[-1]):
                    legs = candidate
                    short_route = True
            else:
                log('Detour blocks safe short forward Fireball approach; '
                    'checking an around-corner navmesh route')
        except (OSError,RuntimeError,ValueError,TimeoutError,
                LiveControlError) as exc:
            log(f'No safe short approach: {exc}; '
                'checking an around-corner navmesh route')
    if not legs and prefer_close:
        legs = diagonal_firing_step(nav, player_pos, mob_pos, dx, dy, old_distance)
        if legs:
            return legs, True, player_pos.position.distance_to(legs[-1])
        return None, False, 0.
    if not legs:
        legs = detour_firing_approach(
            nav, map_id=player_pos.map_id, player=player_pos.position,
            target=mob_pos, attempt=attempt)
        if not legs:
            legs = orbit_firing_position(
                nav, map_id=player_pos.map_id, player=player_pos.position,
                target=mob_pos, attempt=attempt)
            if legs:
                side = 'left' if attempt == 0 else 'right'
                log(f'No corner perch found; orbiting {side} around the '
                    'structure to a doorway firing line')
    return legs, short_route, short_step


def diagonal_firing_step(nav, where, target, dx, dy, distance, *, attempt=0):
    """Try a small left/right approach instead of repeating a blocked angle."""
    close=distance<8.
    forward=max(0.,min(2.8,distance-(4.5 if close else 6.)))
    if not close and forward<1.5:
        return None
    for side in ((-1.,1.) if attempt else (1.,-1.)):
        lateral=(2. if close else 2.5)*side
        point = Vec3(where.x+(dx*forward-dy*lateral)/distance,
                     where.y+(dy*forward+dx*lateral)/distance,
                     where.z+(target.z-where.z)*forward/distance)
        try:
            projected = nav.nearest_point(where.map_id,point)
            if projected is None or projected.distance_to(point)>1.5 or firing_perch_risky(where.map_id,projected):
                continue
            remaining=hypot(projected.x-target.x,projected.y-target.y)
            if not (3.5<=remaining<=8.5 if close else remaining<=distance-1.):
                continue
            raw = nav.find_path(where.map_id,where.position,projected)
            if not raw or raw[0].distance_to(where.position)>1.5 or raw[-1].distance_to(projected)>1.5:
                continue
            legs = validate_nav_path(raw,where.position,projected,max_distance=8,max_step=5)
            if short_path_clear(nav,where.map_id,legs):
                return legs
        except (OSError,RuntimeError,ValueError,TimeoutError,TypeError,AttributeError):
            continue
    return None


def refresh_collision_route(capture,guard,world_position,target_xyz,
                            pid,player_pos,target_guid,entry,legs,log):
    """Revalidate live state after the potentially expensive geometry search."""
    current=capture()
    guard(current)
    current_pid,where=world_position(current)
    valid=(current_pid==pid and where.map_id==player_pos.map_id
           and where.position.distance_to(player_pos.position)<=1.5
           and current.player.target_guid==target_guid and not current.player.in_combat
           and current.combat_target is not None and not current.combat_target.dead
           and current.combat_target.entry_id==entry
           and static_visibility_hint(where.map_id,legs[-1],target_xyz(current)) is True)
    if not valid:
        log('Static firing route became stale during planning; refreshing live state')
    return current,valid


def log_firing_route(log,prefer_close,short_route,short_step,attempt,
                     route_length,legs,target_guid):
    if prefer_close:
        log(f'Local firing approach {attempt+1}/2: {route_length:.1f}y of verified mesh; retaining GUID {target_guid}')
    elif short_route:
        log(f'Fireball range reports valid but no damage: moving '
            f'{short_step:.1f}y toward same GUID {target_guid} '
            f'({attempt+1}/2) with verified short Detour')
    else:
        log(f'No verified spell damage: Detour LOS recovery {attempt+1}/2 '
            f'around cave geometry via {len(legs)-1} legs '
            f'({route_length:.1f}y); target GUID {target_guid}')


def recover_firing_position(
    s: ClientTelemetry, target_guid: str, entry: int, attempt: int, *,
    nav, driver, capture, world_position, target_xyz, pid, quest_id,
    travel, guard, fresh, max_seconds, started, now, sleep, log, prefer_close=False,
) -> tuple[ClientTelemetry, bool]:
    """Walk an observed Detour bend around a cave corner before re-casting.

    Fireball range does not prove line-of-sight. This path remains
    bounded, avoids the mob's melee radius, keeps its exact target GUID,
    uses no proactive retargeting while repositioning, and verifies world
    movement before another cast is permitted.
    """
    if s.player.in_combat:
        log('LOS recovery cannot reposition while already in combat')
        return s, False
    if (s.player.target_guid != target_guid or
            s.combat_target is None or
            s.combat_target.entry_id != entry or
            s.combat_target.dead):
        raise LiveControlError('Target changed before LOS recovery')
    try:
        mob_pos = target_xyz(s)
        observed_pid, player_pos = world_position(s)
    except (WorldPositionError, OSError, ValueError,
            LiveControlError) as exc:
        log(f'Cannot validate target/player XYZ for LOS recovery: {exc}')
        return s, False
    if observed_pid != pid:
        raise LiveControlError('WoW PID changed before LOS recovery')
    dx, dy = mob_pos.x-player_pos.x, mob_pos.y-player_pos.y
    old_distance = hypot(dx,dy)
    from wotlkbuddy.questing.hunt_height_staging import floats_above,target_height_reachable
    if (not 3.5 <= old_distance <= 42 or
            (abs(mob_pos.z-player_pos.z)>6 and not floats_above(s,player_pos,mob_pos) and not target_height_reachable(nav,player_pos,mob_pos))):
        log('No safe LOS reposition: target distance/height outside bounds')
        return s, False
    old_visibility=static_visibility_hint(player_pos.map_id,player_pos.position,mob_pos)
    legs, short_route, short_step = plan_firing_route(
        nav=nav, player_pos=player_pos, mob_pos=mob_pos, dx=dx, dy=dy,
        old_distance=old_distance, attempt=attempt, log=log, prefer_close=prefer_close,
        cancelled=lambda: driver.emergency_stop_requested() or now()-started>=max_seconds)
    if not legs:
        log('No bounded Detour firing position around cave geometry; '
            'not moving directly through an obstructing wall')
        return s, False
    if old_visibility is False and old_distance>=8:
        s,valid=refresh_collision_route(capture,guard,world_position,target_xyz,
            pid,player_pos,target_guid,entry,legs,log)
        if not valid:
            return s,False
    route_length = sum(a.distance_to(b)
                       for a,b in zip(legs, legs[1:]))
    log_firing_route(log,prefer_close,short_route,short_step,attempt,
                     route_length,legs,target_guid)
    kb = getattr(driver, 'keyboard', driver)

    def sample():
        snapshot = capture()
        guard(snapshot)
        sample_pid, position = world_position(snapshot)
        if sample_pid != pid:
            raise LiveControlError('WoW PID changed during LOS recovery')
        if (snapshot.player.target_guid != target_guid or
                snapshot.combat_target is None or
                snapshot.combat_target.entry_id != entry):
            raise LiveControlError('Target changed during LOS recovery')
        return snapshot, position

    result = travel(
        legs, sample=sample, keyboard=kb,
        stop_requested=driver.emergency_stop_requested,
        expected_quest_id=quest_id, expected_map_id=player_pos.map_id,
        max_seconds=min(70, max(15, max_seconds-(now()-started))),
        arrival_yards=1.0, max_recoveries=0,
        can_traverse=lambda a,b: nav.segment_clear(player_pos.map_id,a,b),
        sleep=sleep, now=now, progress=log,
        on_aggro=getattr(driver, 'on_aggro', None),
        # /targetenemy here can replace the exact mob being recovered
        # and can re-pull the same LOS-blocked spider. While travelling
        # toward its verified GUID, use reactive aggro defense only.
        on_threat=None)
    after = fresh(s)
    if (after.player.target_guid != target_guid or
            after.combat_target is None or
            after.combat_target.entry_id != entry):
        raise LiveControlError('Target lost during Detour LOS recovery')
    after_pid, where = world_position(after)
    if after_pid != pid or where.map_id != player_pos.map_id:
        raise LiveControlError('WoW map/PID changed after LOS recovery')
    displacement = hypot(where.x-player_pos.x, where.y-player_pos.y)
    if displacement > 46.0:
        raise LiveControlError('LOS recovery exceeded verified movement bounds')
    if result.stopped_reason != 'complete':
        log('Detour LOS recovery stopped: '+result.stopped_reason)
        if after.player.in_combat:
            raise LiveControlError(
                'Combat began during LOS recovery; unsafe to abandon the attacker')
        return after, False
    if abs(where.z-legs[-1].z) > 2.5:
        log('LOS recovery did not reach the verified firing floor')
        return after, False
    if displacement < 0.5:
        log('Detour LOS recovery did not move the player')
        return after, False
    new_mob = target_xyz(after)
    new_distance = hypot(new_mob.x-where.x, new_mob.y-where.y)
    visibility_improved=(old_visibility is False and 7.<=new_distance<=30.
                         and static_visibility_hint(where.map_id,where.position,new_mob) is True)
    if (not visibility_improved and old_distance-new_distance < 1.0
            and not (old_distance<8 and 3.5<=new_distance<=8.5 and displacement>=1.)):
        log(f'Detour moved but target distance did not improve sufficiently '
            f'({old_distance:.1f} -> {new_distance:.1f}y)')
        return after, False
    log(f'Fireball firing position improved: '
        f'{old_distance:.1f} -> {new_distance:.1f}y via '
        + ('short local Detour' if short_route else 'cave corner Detour')
        + '; retrying cast and verifying target HP/quest credit')
    return after, True
