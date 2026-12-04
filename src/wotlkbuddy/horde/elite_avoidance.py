"""Strength-gated threats are route hazards, not resource recovery opportunities."""
from math import hypot
from time import monotonic

from wotlkbuddy.live.control import LiveControlError

PATROL_CLEARANCE=50.
PATROL_MEMORY_SECONDS=600.
EVACUATION_CLEARANCE=90.
EXCEPTIONAL_RANKS={'elite','rareelite','rare elite','worldboss','world boss','rare'}


def unwinnable_enemy(player,mob):
    """Use observed level, classification and current HP; no entry blacklist."""
    level=getattr(mob,'level',None)
    health=getattr(mob,'health',None)
    return (str(getattr(mob,'classification','')).lower() in EXCEPTIONAL_RANKS
            or isinstance(level,int) and (level<0 or level>player.level+1)
            or isinstance(health,(int,float)) and health>3*player.max_health)


def hard_pack_rejection(plan,player):
    return bool(plan is not None and any(unwinnable_enemy(player,m) for m in plan.enemies))


def patrol_relevant(player,mob,origin):
    return (unwinnable_enemy(player,mob) and abs(mob.position.z-origin.z)<=8
            and mob.position.distance_to(origin)<=65)


def remember_patrol(driver, guid, position, map_id=None, *, now=monotonic):
    """Keep recent observed positions even when a patrol leaves visibility."""
    memory=getattr(driver,'elite_patrol_memory',None)
    if not isinstance(memory,dict):
        memory={}
        driver.elite_patrol_memory=memory
    stamp=now()
    for key,(_,seen) in list(memory.items()):
        if stamp-seen>=PATROL_MEMORY_SECONDS:
            del memory[key]
    previous=memory.get((map_id,guid))
    if previous is not None and previous[0].distance_to(position)>=12:
        old,seen=previous
        memory[(map_id,(guid,round(old.x/10),round(old.y/10)))]=(old,seen)
    memory[(map_id,guid)]=(position,stamp)


def remembered_patrols(driver,map_id=None,*,now=monotonic):
    memory=getattr(driver,'elite_patrol_memory',None)
    if not isinstance(memory,dict):
        return ()
    stamp=now()
    for key,(_,seen) in list(memory.items()):
        if stamp-seen>=PATROL_MEMORY_SECONDS:
            del memory[key]
    return tuple(pos for (seen_map,_),(pos,_) in memory.items()
                 if seen_map is None or map_id is None or seen_map==map_id)


def patrol_path_clear(path,patrols,*,radius=PATROL_CLEARANCE):
    """A 50y XY exclusion; only outward movement is allowed from inside."""
    from wotlkbuddy.horde.threat_scan import distance_to_corridor
    if not path:
        return False
    for pos in patrols:
        previous=hypot(pos.x-path[0].x,pos.y-path[0].y)
        escaped=previous>=radius
        for a,b in zip(path,path[1:]):
            closest=distance_to_corridor(pos,a,(b,))
            final=hypot(pos.x-b.x,pos.y-b.y)
            if escaped:
                if closest<radius:
                    return False
            elif closest<previous-.25 or final<previous-.25:
                return False
            if final>=radius:
                escaped=True
            previous=final
        if not escaped and previous<=hypot(pos.x-path[0].x,pos.y-path[0].y)+.25:
            return False
    return True


def route_closes_on_patrol(position,origin,path):
    """Allow a measured route that consistently moves away from danger."""
    return bool(path and not patrol_path_clear((origin,*path),(position,)))


def reject_patrol_corridor(driver,player,enemies,unknown,origin,path,log,*,map_id=None):
    dangerous=[m for m in (*enemies,*unknown) if patrol_relevant(player,m,origin)]
    for mob in dangerous:
        remember_patrol(driver,mob.guid,mob.position,map_id)
    patrols=remembered_patrols(driver,map_id)
    if not patrol_path_clear((origin,*path),patrols):
        from wotlkbuddy.horde.hunt_routes import remember_pack
        remember_pack(driver,patrols,monotonic())
        if dangerous:
            log('Avoiding unwinnable patrol: '+', '.join(
                f'{m.entry} {m.guid}, level {m.level}, HP {m.health}' for m in dangerous))
        else:
            log('Avoiding remembered elite patrol exclusion zone')
        raise LiveControlError('Unsafe encounter: rare/elite or stronger patrol near route; detour or defer')
    return any(hypot(p.x-origin.x,p.y-origin.y)<PATROL_CLEARANCE for p in patrols)


def reject_selected_threat(state,driver,target_position,origin,path,log,*,map_id=None):
    target=state.combat_target
    if target is None or not unwinnable_enemy(state.player,target):
        return
    from wotlkbuddy.horde.hunt_routes import remember_pack
    try:
        point=target_position(state)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        point=None
    if point is not None:
        remember_pack(driver,[point],monotonic())
        remember_patrol(driver,getattr(state.player,'target_guid',None) or target.entry_id,point,map_id)
    log(f'Avoiding unwinnable selected enemy {target.entry_id}: level {target.level}, HP {target.health}')
    raise LiveControlError('Unsafe encounter: rare/elite or stronger selected enemy; detour or defer')
