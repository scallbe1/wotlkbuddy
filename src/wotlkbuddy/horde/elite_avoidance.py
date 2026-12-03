"""Strength-gated threats are route hazards, not resource recovery opportunities."""
from math import hypot
from time import monotonic

from wotlkbuddy.live.control import LiveControlError

PATROL_CLEARANCE=40.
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
            and mob.position.distance_to(origin)<=50)


def route_closes_on_patrol(position,origin,path):
    """Allow a measured route that consistently moves away from danger."""
    if not path or abs(position.z-origin.z)>8:
        return False
    from wotlkbuddy.horde.threat_scan import distance_to_corridor
    initial=hypot(position.x-origin.x,position.y-origin.y)
    closest=distance_to_corridor(position,origin,path)
    final=hypot(position.x-path[-1].x,position.y-path[-1].y)
    if initial>PATROL_CLEARANCE and closest>PATROL_CLEARANCE:
        return False
    if closest>=initial-.25 and final>initial+1.:
        return False
    return closest<=PATROL_CLEARANCE


def reject_patrol_corridor(driver,player,enemies,unknown,origin,path,log):
    dangerous=[m for m in (*enemies,*unknown) if unwinnable_enemy(player,m)
               and route_closes_on_patrol(m.position,origin,path)]
    if not dangerous:
        return
    from wotlkbuddy.horde.hunt_routes import remember_pack
    remember_pack(driver,[m.position for m in dangerous],monotonic())
    log('Avoiding unwinnable patrol: '+', '.join(
        f'{m.entry} {m.guid}, level {m.level}, HP {m.health}' for m in dangerous))
    raise LiveControlError('Unsafe encounter: rare/elite or stronger patrol near route; detour or defer')


def reject_selected_threat(state,driver,target_position,origin,path,log):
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
    log(f'Avoiding unwinnable selected enemy {target.entry_id}: level {target.level}, HP {target.health}')
    raise LiveControlError('Unsafe encounter: rare/elite or stronger selected enemy; detour or defer')
