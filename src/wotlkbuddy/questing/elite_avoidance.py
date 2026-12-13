"""Strength-gated threats are route hazards, not resource recovery opportunities."""
from math import hypot
from time import monotonic

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.realm_patrols import ALWAYS_AVOID

PATROL_CLEARANCE=50.
PATROL_MEMORY_SECONDS=600.
EVACUATION_CLEARANCE=90.
# Gold dragons only. Silver portraits ('rare', 'rareelite') are winnable at
# questing level -- the user's rule, and Ivar the Foul's camp was abandoned as
# an 'elite patrol' under the old set. Level and health checks below still apply.
EXCEPTIONAL_RANKS={'elite','worldboss','world boss'}


def unwinnable_enemy(player,mob):
    """Use observed level, classification and current HP; no entry blacklist."""
    level=getattr(mob,'level',None)
    health=getattr(mob,'health',None)
    return (getattr(mob,'entry',getattr(mob,'entry_id',None)) in ALWAYS_AVOID
            or str(getattr(mob,'classification','')).lower() in EXCEPTIONAL_RANKS
            or isinstance(level,int) and (level<0 or level>player.level+1)
            or isinstance(health,(int,float)) and health>3*player.max_health)


def hard_pack_rejection(plan,player):
    return bool(plan is not None and any(unwinnable_enemy(player,m) for m in plan.enemies))


def patrol_relevant(player,mob,origin):
    return (unwinnable_enemy(player,mob) and abs(mob.position.z-origin.z)<=8
            and mob.position.distance_to(origin)<=80)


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
    """XY union exclusion, including the swept path between waypoints."""
    from wotlkbuddy.questing.relay_routes import distance_xy
    if not path:
        return False
    if not patrols:
        return True
    def clearance(p):
        return min(hypot(p.x-h.x,p.y-h.y) for h in patrols)
    start=previous=clearance(path[0])
    escaped=start>=radius
    for a,b in zip(path,path[1:]):
        if escaped:
            if any(distance_xy(h,a,b)<radius for h in patrols):
                return False
        else:
            # Inside overlapping circles, increase distance to the union,
            # rather than demanding movement away from every waypoint.
            steps=max(1,int(hypot(b.x-a.x,b.y-a.y)/2)+1)
            for k in range(1,steps+1):
                t=k/steps
                from wotlkbuddy.game.types import Vec3
                d=clearance(Vec3(a.x+(b.x-a.x)*t,a.y+(b.y-a.y)*t,a.z))
                if d<min(previous,radius)-.25:
                    return False
                if escaped and d<radius:
                    return False
                escaped=escaped or d>=radius
                previous=d
    return escaped or previous>start+.25


def reject_patrol_corridor(driver,player,enemies,unknown,origin,path,log,*,map_id=None):
    dangerous=[m for m in (*enemies,*unknown) if patrol_relevant(player,m,origin)]
    for mob in dangerous:
        remember_patrol(driver,mob.guid,mob.position,map_id)
    patrols=remembered_patrols(driver,map_id)
    if not patrol_path_clear((origin,*path),patrols):
        from wotlkbuddy.questing.hunt_routes import remember_pack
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
    from wotlkbuddy.questing.hunt_routes import remember_pack
    try:
        point=target_position(state)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        point=None
    if point is not None:
        remember_pack(driver,[point],monotonic())
        remember_patrol(driver,getattr(state.player,'target_guid',None) or target.entry_id,point,map_id)
    log(f'Avoiding unwinnable selected enemy {target.entry_id}: level {target.level}, HP {target.health}')
    raise LiveControlError('Unsafe encounter: rare/elite or stronger selected enemy; detour or defer')


def static_patrols(driver,map_id):
    geometry=getattr(driver,'realm_patrol_geometry',None)
    return geometry.get(map_id,()) if isinstance(geometry,dict) else ()


def route_patrols(driver,map_id):
    # Evacuation must move away from the observed threat, not be trapped
    # inside a historical patrol sweep by an unrelated future waypoint.
    live=remembered_patrols(driver,map_id)
    if getattr(driver,'hunt_travel_kind',None)=='elite_evacuation':
        return live
    return tuple(dict.fromkeys((*static_patrols(driver,map_id),*live)))


def observe_dangerous_patrols(driver,state,where,mobs):
    """Remember distant hazards from the read-only census before target selection."""
    level=getattr(getattr(state,'player',None),'level',None)
    if isinstance(level,int):
        try:
            driver.player_level=level
        except AttributeError:
            pass
    from wotlkbuddy.live.world_position import passive_creature, observed_race_token
    found=False
    race=observed_race_token(state)
    for mob in mobs:
        if (mob.entry in ALWAYS_AVOID or not passive_creature(mob,race_token=race)) and patrol_relevant(
                    state.player,mob,where.position):
            remember_patrol(driver,mob.guid,mob.position,where.map_id)
            found=True
    return found


def route_patrol_offenders(path,patrols,*,radius=PATROL_CLEARANCE):
    """The patrol anchors that made this route unsafe.

    Detour planners only steer around ``driver.dangerous_hunt_positions``, which
    is 90 seconds of memory about things that actually attacked him. A patrol
    known only from the realm patrol table therefore blocks the road with nothing
    to steer around, and the visit dies reporting that the blocking encounter has
    no verified positions while the obstacle sits in data loaded at startup.
    """
    from wotlkbuddy.questing.relay_routes import distance_xy
    points=list(path)
    if not points or not patrols:
        return ()
    legs=list(zip(points,points[1:])) or [(points[0],points[0])]
    return tuple(h for h in patrols if any(
        distance_xy(h,a,b)<radius or hypot(h.x-p.x,h.y-p.y)<radius
        for a,b in legs for p in points))


def remember_route_patrols(driver,offenders,now=monotonic):
    """Offer the anchors that blocked this route to the detour planners."""
    if not offenders:
        return
    from wotlkbuddy.questing.hunt_routes import remember_pack
    remember_pack(driver,offenders,now())


def gate_realm_route(driver,state,player_position,path_ahead):
    wide=getattr(driver,'patrol_observe',None)
    watched=getattr(driver,'hunt_patrol_watch',False) is True
    if watched and not callable(wide):
        raise LiveControlError('Unsafe encounter: watched patrol crossing requires live census')
    found=False
    if callable(wide):
        found=observe_dangerous_patrols(driver,state,player_position,wide(state,player_position.position))
    from wotlkbuddy.questing.planned_route import active_plan,plan_clear
    plan=active_plan(driver,player_position.map_id,player_position.position)
    if plan is not None and not watched:
        ahead=(player_position.position,*path_ahead[:20])
        if not plan_clear(driver,player_position.map_id,ahead,state.player.level):
            raise LiveControlError('Unsafe encounter: elite closer than planned; replanning')
        return
    hazards=route_patrols(driver,player_position.map_id)
    if watched:
        from wotlkbuddy.questing.elite_evacuation import threatened
        if found or threatened(driver,player_position):
            raise LiveControlError('Unsafe encounter: live elite entered watched corridor; evacuate')
        hazards=remembered_patrols(driver,player_position.map_id)
    if not patrol_path_clear((player_position.position,*path_ahead),hazards):
        if not watched:
            # Name the anchors that were in the way. Without them the caller has
            # a blocked road and nothing to route around, because a catalogued
            # patrol has never bitten anyone.
            remember_route_patrols(driver,route_patrol_offenders(
                (player_position.position,*path_ahead),hazards))
        raise LiveControlError('Unsafe encounter: route enters known realm elite patrol; fresh detour route required')
