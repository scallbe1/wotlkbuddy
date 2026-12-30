"""Strength-gated threats are route hazards, not resource recovery opportunities."""
from math import hypot
from time import monotonic

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.realm_patrols import ALWAYS_AVOID

# No fixed buffers here: every elite check uses each elite's own range for
# this character (questing/elite_threats.py). The 50- and 90-yard buffers
# that used to live here refused routes and evacuated camps well outside an
# elite's real reach (live 20261213-001917 and -003718).
# Gold dragons only. Silver portraits ('rare', 'rareelite') are winnable at
# questing level -- the user's rule, and Ivar the Foul's camp was abandoned as
# an 'elite patrol' under the old set. Level and health checks below still apply.
EXCEPTIONAL_RANKS={'elite','worldboss','world boss'}


def unwinnable_enemy(player,mob):
    """Use observed level, classification and current HP; no entry blacklist."""
    level=getattr(mob,'level',None)
    return (getattr(mob,'entry',getattr(mob,'entry_id',None)) in ALWAYS_AVOID
            or str(getattr(mob,'classification','')).lower() in EXCEPTIONAL_RANKS
            # Orange (two levels up) normal creatures are fair fights; red ones are not. Tried
            # for melee enemies on 20261226: over all runs 3 won of 17, none without a potion.
            or isinstance(level,int) and (level<0 or level>player.level+2)
            or too_big(player,mob)
            or self_healer_above(player,mob)
            or lost_before(player,mob))


def lost_before(player,mob):
    from wotlkbuddy.questing.lost_fights import lost_to
    return lost_to(player,getattr(mob,'entry',getattr(mob,'entry_id',None)))


def self_healer_above(player,mob):
    """A creature that heals itself, above his level and with more health than
    he has: it heals faster than he hurts it until he can interrupt
    (Counterspell, level 24). Live 20261221-043443: four deaths to level 19-20
    Vile Fin Oracles (404-433 health, Healing Wave) at 18 with 307. A small
    healer such as a Scarlet Friar is still sheeped or burned down."""
    from wotlkbuddy.combat.mob_roles import heals_itself
    level=getattr(mob,'level',None)
    health=getattr(mob,'health',None)
    entry=getattr(mob,'entry',getattr(mob,'entry_id',None))
    return (isinstance(level,int) and level>player.level and isinstance(health,(int,float))
            and health>player.max_health and heals_itself(entry))


def hard_pack_rejection(plan,player):
    return bool(plan is not None and any(unwinnable_enemy(player,m) for m in plan.enemies))


FAR_ABOVE=4             # levels: he keeps out of its sight, as with an elite


def far_above(player,mob):
    """An ordinary creature so far above him that he must not be seen by it.

    Live 20261227-061327: Sharptalon (31, he was 26) walks its round past the
    Ashenvale Outrunners. He saw it 42 yards off, stood in its way to pull it,
    then sat down to eat beside its path, and died to it twice.
    """
    level=getattr(mob,'level',None)
    mine=getattr(player,'level',None)
    return (isinstance(level,int) and isinstance(mine,int)
            and (level<0 or level>=mine+FAR_ABOVE))


def too_big(player,mob):
    """More than three times his health: he cannot win it, whatever its portrait.

    Live 20261228-190055: Sister Riven (28, he was 29; a silver elite, 2196
    health to his 683) walked about 50 yards from the harpy he opened on, and
    joined. He was dead eleven seconds later.
    """
    health,mine=getattr(mob,'health',None),getattr(player,'max_health',None)
    return (isinstance(health,(int,float)) and isinstance(mine,(int,float)) and health>3*mine>0)


def patrol_relevant(player,mob,origin):
    """A gold elite, an always-avoid creature, or one far above him or far too big for him.

    Only those: a level 21 Gray Bear in Hillsbrad (normal, two levels above
    him) was remembered as an 'elite patrol', and every route past where it
    had stood was refused until the run gave up (live 20261213-061106). A
    strong normal creature up to three levels above is the pull check's
    business, not a wall.
    """
    gold=(getattr(mob,'entry',getattr(mob,'entry_id',None)) in ALWAYS_AVOID
          or str(getattr(mob,'classification','')).lower() in EXCEPTIONAL_RANKS
          or far_above(player,mob) or too_big(player,mob))
    from wotlkbuddy.questing.elite_threats import on_long_round
    # One that counts only when he sees it is seen from up a slope too, not only on his own floor.
    floor=40 if on_long_round(getattr(mob,'entry',getattr(mob,'entry_id',None))) else 8
    return (gold and abs(mob.position.z-origin.z)<=floor
            and mob.position.distance_to(origin)<=80)


def remember_patrol(driver, guid, position, map_id=None, *, now=monotonic, entry=None):
    """Keep recent observed positions even when a patrol leaves visibility."""
    if entry is not None:
        entries=getattr(driver,'elite_entries',None)
        if not isinstance(entries,dict):
            entries={}
            driver.elite_entries=entries
        entries[guid]=entry
    memory=getattr(driver,'elite_patrol_memory',None)
    if not isinstance(memory,dict):
        memory={}
        driver.elite_patrol_memory=memory
    stamp=now()
    previous=memory.get((map_id,guid))
    if previous is not None and previous[0].distance_to(position)>=12:
        old,seen=previous
        memory[(map_id,(guid,round(old.x/10),round(old.y/10)))]=(old,seen)
    memory[(map_id,guid)]=(position,stamp)


def remembered_patrols(driver,map_id=None,*,now=monotonic):
    memory=getattr(driver,'elite_patrol_memory',None)
    if not isinstance(memory,dict):
        return ()
    from wotlkbuddy.questing.elite_threats import live_zones, player_level, predicted_positions
    positions=predicted_positions(driver,map_id,memory,now())
    return live_zones(map_id,player_level(driver),positions)


def patrol_path_clear(path,patrols,*,level=20):
    """No point of the path, or of the swept legs between, inside any elite's zone.

    A start already inside a zone must move outward (the gap may not shrink).
    """
    from wotlkbuddy.questing.relay_routes import distance_xy
    from wotlkbuddy.questing.elite_threats import near_path, radius_of
    if not path:
        return False
    from wotlkbuddy.questing.elite_threats import separated_floor
    patrols=tuple(h for h in near_path(tuple(patrols),tuple(path))
                  if not separated_floor(h,path,level))
    if not patrols:
        return True
    radii=[radius_of(h,level) for h in patrols]
    def clearance(p):
        return min(hypot(p.x-h.x,p.y-h.y)-r for h,r in zip(patrols,radii))
    radius=0.
    start=previous=clearance(path[0])
    escaped=start>=radius
    for a,b in zip(path,path[1:]):
        if escaped:
            if any(distance_xy(h,a,b)<r for h,r in zip(patrols,radii)):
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
        remember_patrol(driver,mob.guid,mob.position,map_id,entry=getattr(mob,'entry',None))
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
    from wotlkbuddy.questing.elite_threats import gap
    return gap(origin,patrols,getattr(player,'level',20))<0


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
        remember_patrol(driver,getattr(state.player,'target_guid',None) or target.entry_id,point,map_id,
                        entry=getattr(target,'entry_id',None))
    if (getattr(driver,'hunt_travel_kind',None)=='elite_evacuation'
            and patrol_path_clear((origin,*path),remembered_patrols(driver,map_id))):
        return      # he is walking away from it; being selected does not stop that
    log(f'Avoiding unwinnable selected enemy {target.entry_id}: level {target.level}, HP {target.health}')
    raise LiveControlError('Unsafe encounter: rare/elite or stronger selected enemy; detour or defer')


def static_patrols(driver,map_id):
    """Every hostile gold elite on this map from realm data, as zones."""
    from wotlkbuddy.questing.elite_threats import player_level, static_zones
    if map_id is None:
        return ()
    # Extra points a caller pinned on the driver (tests, operator overrides).
    extra=getattr(driver,'realm_patrol_geometry',None)
    extra=tuple(extra.get(map_id,())) if isinstance(extra,dict) else ()
    return static_zones(map_id,player_level(driver),getattr(driver,'player_race','') or '')+extra


def route_patrols(driver,map_id):
    # Evacuation must move away from the observed threat, not be trapped
    # inside a historical patrol sweep by an unrelated future waypoint.
    live=remembered_patrols(driver,map_id)
    if getattr(driver,'hunt_travel_kind',None)=='elite_evacuation':
        return live
    return tuple(dict.fromkeys((*static_patrols(driver,map_id),*live)))


def observe_dangerous_patrols(driver,state,where,mobs):
    """Remember distant hazards from the read-only census before target selection."""
    from wotlkbuddy.questing.elite_threats import remember_character
    remember_character(driver,state)
    from wotlkbuddy.live.world_position import passive_creature, observed_race_token
    found=False
    race=observed_race_token(state)
    for mob in mobs:
        if (mob.entry in ALWAYS_AVOID or not passive_creature(mob,race_token=race)) and patrol_relevant(
                    state.player,mob,where.position):
            remember_patrol(driver,mob.guid,mob.position,where.map_id,entry=getattr(mob,'entry',None))
            found=True
    return found


def route_patrol_offenders(path,patrols,*,level=20):
    """The patrol anchors that made this route unsafe.

    Detour planners only steer around ``driver.dangerous_hunt_positions``, which
    is 90 seconds of memory about things that actually attacked him. A patrol
    known only from the realm patrol table therefore blocks the road with nothing
    to steer around, and the visit dies reporting that the blocking encounter has
    no verified positions while the obstacle sits in data loaded at startup.
    """
    from wotlkbuddy.questing.relay_routes import distance_xy
    from wotlkbuddy.questing.elite_threats import near_path, radius_of
    points=list(path)
    if not points or not patrols:
        return ()
    legs=list(zip(points,points[1:])) or [(points[0],points[0])]
    from wotlkbuddy.questing.elite_threats import separated_floor
    return tuple(h for h in near_path(tuple(patrols),tuple(points)) if not separated_floor(h,points,level) and any(
        distance_xy(h,a,b)<radius_of(h,level) or hypot(h.x-p.x,h.y-p.y)<radius_of(h,level)
        for a,b in legs for p in points))


def remember_route_patrols(driver,offenders,now=monotonic):
    """Offer the anchors that blocked this route to the detour planners."""
    if not offenders:
        return
    from wotlkbuddy.questing.hunt_routes import remember_pack
    remember_pack(driver,offenders,now())


def gate_realm_route(driver,state,player_position,path_ahead):
    from wotlkbuddy.questing.elite_threats import remember_character
    remember_character(driver,state)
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
            offenders=route_patrol_offenders((player_position.position,*path_ahead),hazards)
            remember_route_patrols(driver,offenders)
            detail=patrol_description(player_position.position,offenders)
            raise LiveControlError('Unsafe encounter: route enters known realm elite patrol; fresh detour route required'+detail)
        raise LiveControlError('Unsafe encounter: live elite entered watched corridor; evacuate')


def patrol_description(origin,offenders):
    from wotlkbuddy.questing.elite_threats import nearest, radius_of
    zone=nearest(origin,offenders)
    if zone is None:
        return ''
    name=getattr(zone,'name','') or 'unidentified elite'
    distance=hypot(zone.x-origin.x,zone.y-origin.y)
    return f' ({name}, hazard point {distance:.0f}y away, exclusion radius {radius_of(zone,20):.0f}y)'
