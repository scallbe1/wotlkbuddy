"""Proactive path-corridor threat scanning for WoW 3.3.5a.

Never treat /targetenemy as proof of distance or hostile intent. Targets are
double checked with read-only creature GUID, UnitReaction and world XYZ.
"""
from __future__ import annotations

from math import hypot
from time import sleep as real_sleep
from typing import Callable, Sequence

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.combat import mob_roles
from wotlkbuddy.questing.elite_avoidance import (reject_patrol_corridor,
    reject_selected_threat, hard_pack_rejection, patrol_relevant)
from wotlkbuddy.questing.elite_evacuation import patrol_scan_gate
from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.questing.defense import defend_against_aggro
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError, TargetInterrupted
from wotlkbuddy.live.world_position import WorldPosition, WorldPositionError


def entrance_scan_scope(driver, path_ahead, detection_yards, corridor_yards):
    """Scan the connected approach, not just the next walking waypoint."""
    if isinstance(getattr(driver,'entrance_approach_guid',None),str) and path_ahead:
        planned=getattr(driver,'entrance_guard_path',())
        # The movement command remains bounded to its own stage. Only extend
        # observation along the remaining verified mesh, never a straight line
        # through the ceiling toward the objective.
        ahead=list(path_ahead)
        if isinstance(planned,tuple) and planned:
            index=min(range(len(planned)),key=lambda i:planned[i].distance_to(ahead[-1]))
            if planned[index].distance_to(ahead[-1])<=1.:
                distance=0.
                for point in planned[index+1:]:
                    distance+=ahead[-1].distance_to(point)
                    if distance>detection_yards:
                        break
                    ahead.append(point)
        return tuple(ahead), detection_yards, corridor_yards
    if getattr(driver,'objective_clearance_active',False) is True and path_ahead:
        return path_ahead[:1], min(detection_yards,20.), min(corridor_yards,10.)
    return path_ahead,detection_yards,corridor_yards


def camp_pull_made(driver,state,log):
    from wotlkbuddy.questing.patrol_hold import require_camp_pull
    return require_camp_pull(driver,state,log)


def isolation_order(driver,candidates,enemies):
    from wotlkbuddy.questing.isolation import isolation_order as order, note_positions
    note_positions(driver,enemies)
    return order(driver,candidates)


def entrance_guard_order(driver,candidates,enemies,origin,path):
    """Prefer exterior defenders in route order over the required enemy."""
    goal=getattr(driver,'entrance_approach_guid',None)
    if not isinstance(goal,str):
        if getattr(driver,'forward_object_route',False) is True:
            def priority(row):
                distance,guid,_=row
                mob=next((m for m in enemies if m.guid==guid),None)
                adds=sum(e.guid!=guid and (e.position.distance_to(origin)<20 or
                         e.position.distance_to(mob.position)<16) for e in enemies) if mob else len(enemies)
                return distance>12,adds,abs(distance-31.)
            return sorted(candidates,key=priority)
        return sorted(candidates,key=lambda row:(0,row[0]) if row[0]<=20 else (1,abs(row[0]-32)))
    positions={m.guid:m.position for m in enemies}
    def rank(row):
        point=positions.get(row[1])
        along=0.
        best=float('inf')
        progress=0.
        start=origin
        if point is not None:
            for end in path:
                dx,dy,dz=end.x-start.x,end.y-start.y,end.z-start.z
                length=start.distance_to(end)
                t=max(0.,min(1.,((point.x-start.x)*dx+(point.y-start.y)*dy+
                                (point.z-start.z)*dz)/max(length**2,.001)))
                projection=Vec3(start.x+t*dx,start.y+t*dy,start.z+t*dz)
                gap=projection.distance_to(point)
                if gap<best:
                    best=gap
                    along=progress+t*length
                progress+=length
                start=end
        # Prefer a ranged opening on an accessible guard, not the boss across
        # floors or the nearest body already in melee range.
        return row[1]==goal, (0,abs(row[0]-32.)) if row[0]>=20 else (1,along),along
    return sorted(candidates,key=rank)


def reacquired_corridor_candidate(state,candidates):
    """An exact other observed corridor GUID may be a valid new pull."""
    return next((row for row in candidates if row[1]==state.player.target_guid
                 and state.combat_target and state.combat_target.entry_id==row[2]),None)


def verified_same_entry_substitute(state,candidates):
    """Accept the creature actually selected when its name selects a sibling.

    Keyboard targeting goes by name, so two creatures sharing one name defeat
    exact GUID acquisition for the whole pull: /targetexact keeps returning the
    nearer same-name mob. The substitute must still be a live, attackable,
    hostile unit of an entry already observed on this route and verified in
    Fireball range, so pack membership comes from the scan and eligibility from
    the target frame, never from the ambiguous name. Later gates re-measure the
    selected creature's live position against the corridor.
    """
    if not state.player.target_guid:
        return None
    target=getattr(state,'combat_target',None)
    return next((row for row in candidates if verified_ranged_target(target,row[2])),None)


def distance_to_corridor(point: Vec3, start: Vec3,
                         waypoints: Sequence[Vec3]) -> float:
    """2D distance to the upcoming Detour polyline, without extrapolating."""
    previous = start
    best = float('inf')
    for end in waypoints:
        dx, dy = end.x-previous.x, end.y-previous.y
        length2 = dx*dx+dy*dy
        t = max(0., min(1., (
            (point.x-previous.x)*dx+(point.y-previous.y)*dy)/length2
            )) if length2>1e-6 else 0.
        closest_x=previous.x+t*dx
        closest_y=previous.y+t*dy
        best=min(best,hypot(point.x-closest_x,point.y-closest_y))
        previous=end
    return best


ALTERNATE_COMPANY_YARDS = 20.


def alternate_company(guid, enemies):
    """How many other observed hostiles stand close enough to join a pull of `guid`."""
    me = next((e for e in enemies if e.guid == guid), None)
    if me is None:
        return 0
    return sum(1 for e in enemies if e.guid != guid
               and e.position.distance_to(me.position) <= ALTERNATE_COMPANY_YARDS)


def refused_group_mobs(guid, enemies):
    """The creatures a refused pull would have brought."""
    me = next((e for e in enemies if e.guid == guid), None)
    if me is None:
        return ()
    return tuple(e for e in enemies
                 if e.guid == guid or
                 e.position.distance_to(me.position) <= ALTERNATE_COMPANY_YARDS)


def group_is_fightable(state, group):
    """Two ordinary enemies at or below the Mage are a pull, not an obstacle.

    A refused group is remembered so the Detour planner stops offering that
    corridor. Right for a pack he cannot win; wrong for the pair of guards the operator
    says he should simply take -- the memo routed him away from the fight the
    encounter budget already allows, so the pull assessment never ran and the
    run produced nine replans and no close (live 20261217-144900). Unknown
    fields read as unfightable: this only decides whether to avoid.
    """
    player = getattr(state, 'player', None)
    resources = getattr(state, 'resources', None)
    if player is None or resources is None or len(group) > 2 or len(group) < 2:
        return False
    if getattr(player, 'in_combat', False) or getattr(player, 'dead', False):
        return False
    if not getattr(player, 'max_health', 0) or not getattr(resources, 'max_mana', 0):
        return False
    if player.health < .90 * player.max_health or resources.mana < .80 * resources.max_mana:
        return False
    if not all(getattr(mob, 'classification', '') == 'normal' for mob in group):
        return False
    if not all(mob.level is not None and 0 < mob.level <= player.level for mob in group):
        return False
    # Scanned enemies carry current health only (encounter.Enemy); a full-health
    # guard reads the same. Live 20261217-225038 crashed on 'max_health'.
    sizes = [getattr(mob, 'max_health', None) or getattr(mob, 'health', None) for mob in group]
    if not all(size and size <= 1.15 * player.max_health for size in sizes):
        return False
    return sum(sizes) <= 2.0 * player.max_health

def refused_group_positions(guid, enemies):
    """Where a refused pull would have brought the whole group from."""
    me = next((e for e in enemies if e.guid == guid), None)
    if me is None:
        return ()
    return tuple(e.position for e in enemies
                 if e.guid == guid or
                 e.position.distance_to(me.position) <= ALTERNATE_COMPANY_YARDS)


def assess_alternate_guard(state,driver,company,entry,log):
    """Defer a single possible add to the full live pull assessment."""
    if (company!=1 or getattr(driver,'forward_object_route',False) is not True
            or not callable(getattr(driver,'assess_pull',None))
            or not verified_ranged_target(state.combat_target,entry)):
        return False
    p,r=state.player,state.resources
    if r is None or p.in_combat or p.dead:
        return False
    if p.health<.90*p.max_health or r.mana<.80*r.max_mana:
        log(f'One possible add near {entry}. Recovering before another scan '
            f'(HP {p.health}/{p.max_health}, mana {r.mana}/{r.max_mana})')
        raise LiveControlError('Unsafe encounter: resource-gated corridor pack; recover and re-approach same objective')
    log(f'One possible add near {entry}. Checking the selected guard and its neighbours')
    return True


def forget_miss(awareness,guid,here):
    """A miss from the bottom of the stairs says nothing about the top."""
    if awareness is None:
        return
    spots=getattr(awareness,'pick_spots',None)
    if not isinstance(spots,dict):
        spots=awareness.pick_spots={}
    missed=getattr(awareness,'missed',None)
    before=spots.get(guid)
    if isinstance(missed,dict) and guid in missed and before is not None and before.distance_to(here)>3.:
        missed.pop(guid)
    if not isinstance(missed,dict) or guid not in missed:
        spots[guid]=here


def face_pick(state,guid,enemies,driver,fresh,log,awareness=None):
    """Turn to the chosen enemy before selecting it.

    Tab only finds what is in front of him, and he must face it to cast
    anyway. Live 20261222-174555: on the keep stairs both the name and Tab
    kept giving a Raging Rot Hide nine yards below.
    """
    from math import atan2,pi
    from wotlkbuddy.live.face_point import face_point
    locate=getattr(driver,'combat_position',None)
    mob=next((e for e in enemies if e.guid==guid),None)
    if mob is None or not callable(locate) or getattr(driver,'keyboard',None) is None:
        return state
    where=locate(state)
    forget_miss(awareness,guid,where.position)
    off=(atan2(mob.position.y-where.position.y,mob.position.x-where.position.x)-where.facing_rad+pi)%(2*pi)-pi
    if abs(off)<=.6:
        return state
    try:
        return face_point(mob.position,capture=lambda:fresh(state,.05),keyboard=driver.keyboard,position=locate,
                          stop_requested=lambda:driver.emergency_stop_requested() or not driver.wow_is_foreground())
    except LiveControlError as exc:
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise
        log(f'Could not turn to the chosen enemy first ({exc}); selecting it from here')
        return fresh(state)


def acquire_corridor_target(state, chosen_guid, chosen_entry, *, awareness, candidates, driver, fresh, max_targets, pack_positions, log, remember_failure=True, enemies=()):
    from wotlkbuddy.questing.hunt_routes import remember_pack
    from time import monotonic
    # Reacquire the exact GUID after cycling: never select by ambiguous name.
    if awareness is not None and state.player.target_guid!=chosen_guid:
        state=face_pick(state,chosen_guid,enemies,driver,fresh,log,awareness)
    if state.player.target_guid!=chosen_guid:
        if awareness is not None:
            state=awareness.acquire(state,chosen_guid,chosen_entry)
            if state.player.in_combat:
                return state,chosen_guid,chosen_entry
            if state.player.target_guid!=chosen_guid:
                alternative=reacquired_corridor_candidate(state,candidates)
                if alternative is None:
                    # A name mismatch does not prove the entire observed pack
                    # is impassable. Try other spatially verified candidates.
                    for _,other_guid,other_entry in candidates[:3]:
                        if other_guid==chosen_guid:
                            continue
                        state=awareness.acquire(state,other_guid,other_entry)
                        if state.player.in_combat:
                            return state,other_guid,other_entry
                        alternative=reacquired_corridor_candidate(state,candidates)
                        if alternative is not None:
                            break
                if alternative is None:
                    substitute=verified_same_entry_substitute(state,candidates)
                    if substitute is not None:
                        chosen_guid=state.player.target_guid
                        chosen_entry=substitute[2]
                        log(f'Using verified same-name corridor enemy {chosen_entry} {chosen_guid}')
                        return state,chosen_guid,chosen_entry
                    if remember_failure:
                        remember_pack(driver,pack_positions,monotonic())
                    raise LiveControlError('Unsafe encounter: could not acquire exact discovered hostile GUID')
                distance,chosen_guid,chosen_entry=alternative
                company=alternate_company(chosen_guid,enemies)
                if company and not assess_alternate_guard(state,driver,company,chosen_entry,log):
                    # Live: Tab fell on a bear standing with two apprentices
                    # behind trees; pulling it "alone" brought all three.
                    driver.chat('/cleartarget')
                    # Record where that group stands. The Detour planners
                    # already steer around these positions, and without the
                    # memo the next plan brings him back to the same faces on
                    # the same side. Live 20261217-041231 behind Captain
                    # Vachon: a zealot with two friars that he neither needs
                    # nor can pull alone, and the route kept offering it.
                    group = refused_group_mobs(chosen_guid, enemies)
                    fighting = group_is_fightable(state, group)
                    if group and not fighting:
                        remember_pack(driver, tuple(mob.position for mob in group), monotonic())
                    log(f'Alternate corridor enemy {chosen_entry} {chosen_guid} is not alone '
                        f'({company} others within {ALTERNATE_COMPANY_YARDS:.0f}y); not pulling it'
                        + (f'; {len(group)} ordinary at his level, worth taking' if fighting
                           else (f', and planning around {len(group)} of them' if group else '')))
                    raise LiveControlError('Unsafe encounter: could not acquire exact discovered hostile GUID')
                log(f'Using alternate verified corridor enemy {chosen_entry} {chosen_guid}')
        else:
            for _ in range(max_targets+2):
                driver.chat('/targetenemy')
                state=fresh(state)
                if state.player.in_combat:
                    return state,chosen_guid,chosen_entry
                if state.player.target_guid==chosen_guid:
                    break
            else:
                raise LiveControlError('Could not reselect exact scanned hostile GUID')
    return state,chosen_guid,chosen_entry


def assess_corridor_pull(driver,assess,state):
    """Authorize control only for the verified hostile blocking this route."""
    prior=getattr(driver,'assessing_travel_corridor',False)
    driver.assessing_travel_corridor=True
    try:
        return assess(state,getattr(driver,'active_quest_entries',()))
    finally:
        driver.assessing_travel_corridor=prior


def recover_rejected_corridor(state,plan,*,driver,assess,guard,log):
    """Resolve a weak resource-gated pull at its firing position, once."""
    from wotlkbuddy.questing.encounter import weak_approach_strength
    recover=getattr(driver,'recover_corridor_resources',None)
    resources=state.resources
    if (not callable(recover) or plan is None or plan.allowed or
            state.player.in_combat or resources is None or
            not weak_approach_strength(state.player,plan.enemies) or
            hard_pack_rejection(plan,state.player) or
            not (state.player.health<.95*state.player.max_health
                 or resources.mana<.85*resources.max_mana)):
        return state,plan,False
    if not (plan.reason in ('linked group exceeds conservative Mage combat budget',
                            'health or mana too low for a fresh pull',
                            'independent pull window changed; reobserve')
            or plan.reason.startswith('three-enemy budget:')):
        return state,plan,False
    log('Actual pull assessment needs resources: restoring here before reassessing the same target')
    guid=state.player.target_guid
    state=recover(state)
    guard(state)
    if state.player.in_combat or state.player.target_guid!=guid:
        return state,plan,True
    state,plan=assess_corridor_pull(driver,assess,state)
    guard(state)
    return state,plan,True


def tactical_status(driver,kind):
    update=getattr(driver,'set_activity_status',None)
    if callable(update):
        update(kind)


def scan_with_tactical_status(driver,scan):
    tactical_status(driver,'clear')
    try:
        return scan()
    finally:
        if getattr(driver,'_tactical_activity',None)!='range':
            tactical_status(driver,'clear')


def can_close_range(state,*,origin,ahead,target_position,candidates,blocked_nearby):
    """Only approach an isolated distant enemy along the existing route.

    The travel follower still checks geometry, combat and fresh threats.
    Never bypass a linked group or charge directly toward a selected GUID.
    """
    if len(candidates)!=1 or blocked_nearby or not ahead or state.player.in_combat:
        return False
    target=state.combat_target
    if (not target or target.dead or not target.attackable or
            state.player.target_guid!=candidates[0][1] or target.entry_id!=candidates[0][2] or
            target.reaction not in (1,2,3) or target.fireball_in_range is not False):
        return False
    try:
        actual=target_position(state)
    except (OSError,RuntimeError,ValueError):
        return False
    distance=origin.distance_to(actual)
    return (30<distance<=42 and abs(actual.z-origin.z)<=4 and
            ahead[0].distance_to(actual)<distance-1 and
            distance_to_corridor(actual,origin,ahead)<=12)


def credited(before, after):
    from wotlkbuddy.questing.combat import objective_progress
    old = {(q.quest_id, obj.index): objective_progress(obj.description)
           for q in before for obj in q.objectives
           if obj.kind == 'monster' and not obj.done}
    for q in after:
        for obj in q.objectives:
            key = (q.quest_id, obj.index)
            if key not in old or old[key] is None:
                continue
            nxt = objective_progress(obj.description)
            if nxt is not None and nxt[1] == old[key][1] and (
                    nxt[0] > old[key][0] or obj.done):
                return True
    return False


def corridor_geometry_clear(check,origin,actual,guid,log):
    if check is None:
        return True
    try:
        if check(origin,actual):
            return True
        log(f'Scanned hostile {guid} is behind blocked cave geometry after reacquisition; deferring preemptive pull')
    except (OSError,RuntimeError,ValueError,TimeoutError,LiveControlError) as exc:
        log(f'Cannot verify direct approach for {guid} after reacquisition: {exc}; deferring pull')
    return False


def corridor_relevant(mob,origin,path_ahead):
    return (abs(mob.position.z-origin.z)<=8 and
            (mob.position.distance_to(origin)<=20 or
             distance_to_corridor(mob.position,origin,path_ahead)<=18 or
             roster_threat_reaches_route(mob.entry,mob.position,origin,path_ahead)))


def roster_threat_reaches_route(entry,position,origin,path_ahead):
    """True when the realm detection circle around a rostered mob reaches
    the remaining route.  ``mob_roles`` carries each rostered entry's
    ``creature_template.detection_range``; a mob whose circle crosses the
    route will pull itself as Detour walks past, so deferring its pull is
    not a real safety win -- engage on our terms instead."""
    detection=mob_roles.detection_yards(entry)
    return detection is not None and distance_to_corridor(
        position,origin,path_ahead)<=detection+2.0


def beyond_corridor(entry,position,origin,path_ahead,corridor_yards):
    """Off-corridor unless a rostered mob's detection circle still crosses."""
    if distance_to_corridor(position,origin,path_ahead)<=corridor_yards:
        return False
    return not roster_threat_reaches_route(entry,position,origin,path_ahead)


def approaching_unknown(mob,origin,path_ahead):
    distance=mob.position.distance_to(origin)
    corridor=distance_to_corridor(mob.position,origin,path_ahead)
    moving_away=(corridor>=hypot(mob.position.x-origin.x,mob.position.y-origin.y)-1
                 and path_ahead[0].distance_to(mob.position)>distance+1)
    return distance<=26 and corridor<=18 and not moving_away


def verified_ranged_target(target,entry):
    return bool(target and target.entry_id==entry and not target.dead and target.attackable
                and target.reaction is not None and 1<=target.reaction<=3
                and target.fireball_in_range is True)


def verify_turned_target(state,guid,entry):
    """Distinguish GUID loss from a live target losing range or eligibility."""
    target=state.combat_target
    if state.player.target_guid!=guid or not verified_ranged_target(target,entry):
        raise TargetInterrupted(
            'Unsafe encounter: target changed while turning for ranged pull; '
            f'expected GUID={guid}, selected={state.player.target_guid}, '
            f'entry={getattr(target,"entry_id",None)}, '
            f'fireball_in_range={getattr(target,"fireball_in_range",None)}, '
            f'dead={getattr(target,"dead",None)}, '
            f'attackable={getattr(target,"attackable",None)}, '
            f'reaction={getattr(target,"reaction",None)}')


def corridor_pack(enemies,pack_positions,origin):
    return tuple(e for e in enemies if e.position in pack_positions or
                 (origin is not None and e.position.distance_to(origin)<=24.))


def weaker_corridor(state,enemies,unknown,pack_positions,driver=None,*,origin=None):
    """Use live levels and HP rather than geometry alone to assess a small pack."""
    from wotlkbuddy.questing.encounter import manageable_corridor_budget
    from wotlkbuddy.combat.crowd_control import is_caster
    # Count nearby possible arrivals even when they are outside the walking corridor.
    pack=corridor_pack(enemies,pack_positions,origin)
    from wotlkbuddy.questing.objective_clearance import objective_pair_budget
    if (getattr(driver,'objective_clearance_active',False) is True
            and objective_pair_budget(state,pack,unknown)):
        return True
    # Without a measured origin there is no evidence to exclude any unit.
    return (not unknown and (origin is not None or len(pack)==len(enemies))
            and not any(is_caster(e) for e in pack)
            and (len([m for m in pack if not gray_to(state.player,m)])<2 or heal_reserve(state))
            and manageable_corridor_budget(state.player,state.resources,pack,approach=True))


def rest_can_help(state):
    """False at full health and mana: resting cannot change the verdict."""
    player,res=state.player,getattr(state,'resources',None)
    return not (res is not None and player.health>=.95*max(1,player.max_health)
                and res.mana>=.85*max(1,res.max_mana))


def gray_to(player,mob):
    from wotlkbuddy.questing.encounter import gray_to as gray
    return gray(player,mob)


def heal_reserve(state):
    """A healing potion or a bandage in the bags.

    Live: three Moonrage Gluttons were judged a weak corridor pack with no
    potion and no bandage on hand; two melee attackers killed the mage in
    25 seconds. Three is only an approach with a way to heal mid-fight.
    """
    from wotlkbuddy.combat.consumables import HEALING_POTIONS
    supplies=getattr(state,'mage_supplies',None)
    if sum(getattr(supplies,'bandage_totals',()) or ())>0:
        return True
    from wotlkbuddy.professions.catalog import heals_enough
    obs=getattr(state,'potion_inventory',None)
    return any(s.item in HEALING_POTIONS and s.quantity>0 and heals_enough(s.item,state.player) for s in getattr(obs,'stacks',()) or ())


def weak_bend_step(state,enemies,unknown,points,origin,path_ahead,candidates,behind,driver,*,strength_only=False):
    """Observe a weak obstructed bend, then allow one short checked walking leg.

    Distant bodies behind the wall are not simultaneous attackers. This is
    movement permission only, never cast permission or a group pull.
    """
    from wotlkbuddy.combat.crowd_control import is_caster
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    from wotlkbuddy.questing.encounter import weak_approach_strength
    p,r=state.player,state.resources
    if (unknown or candidates or not behind or not path_ahead
            or not getattr(driver,'active_quest_entries',())
            or getattr(driver,'hunt_travel_kind',None)=='retreat'
            or p.dead or p.in_combat or r is None
            or origin.distance_to(path_ahead[0])>8):
        return False
    pack=corridor_pack(enemies,points,origin)
    if not pack or any(not weak_approach_strength(p,(m,)) or is_caster(m)
                       or unwinnable_enemy(p,m) for m in pack):
        return False
    # Bound the immediate exposure, not the number visible down the corridor.
    immediate=tuple(m for m in pack if min(m.position.distance_to(origin),
                                          m.position.distance_to(path_ahead[0]))<=12)
    if len(immediate)>2 or sum(m.health for m in immediate)>2*p.max_health:
        return False
    return strength_only or (p.health>=.90*p.max_health and r.mana>=.75*r.max_mana)


def corridor_advance_allowed(state,enemies,unknown,points,origin,path,candidates,behind,driver,log):
    if weak_bend_step(state,enemies,unknown,points,origin,path,candidates,behind,driver):
        log('Patrol bend: one checked forward leg, then rescan; no blocked-corridor memory')
        return True
    return weaker_corridor(state,enemies,unknown,points,driver,origin=origin)


def safe_departure(driver, origin, path_ahead, enemies, unknown):
    """A retreat must increase clearance, not force a pull past a bend."""
    if getattr(driver,'hunt_travel_kind',None)!='retreat' or not path_ahead or unknown:
        return False
    nearby=[e for e in enemies if e.position.distance_to(origin)<=35]
    if not nearby:
        return False
    # Check the whole upcoming polyline, not a single endpoint or 2D radius.
    for mob in nearby:
        pos=mob.position
        start=origin
        initial=origin.distance_to(pos)
        for end in path_ahead:
            dx,dy,dz=end.x-start.x,end.y-start.y,end.z-start.z
            norm=dx*dx+dy*dy+dz*dz
            t=max(0.,min(1.,((pos.x-start.x)*dx+(pos.y-start.y)*dy+
                             (pos.z-start.z)*dz)/norm)) if norm else 0.
            closest=Vec3(start.x+t*dx,start.y+t*dy,start.z+t*dz)
            if closest.distance_to(pos)<min(initial,24.)-.1:
                return False
            start=end
        if path_ahead[-1].distance_to(pos)<initial+1.:
            return False
    return True


def blocked_caster_hazards(enemies,blocked_nearby,origin,path_ahead):
    """A blocked firing line does not make a caster safe to walk past."""
    blocked={guid for _,guid in blocked_nearby}
    hazards=[]
    for mob in enemies:
        if mob.guid not in blocked or not mob_roles.is_caster(mob.entry):
            continue
        if abs(mob.position.z-origin.z)>6:
            continue
        radius=mob_roles.detection_yards(mob.entry) or mob_roles.default_detection_yards()
        initial=hypot(mob.position.x-origin.x,mob.position.y-origin.y)
        closest=distance_to_corridor(mob.position,origin,path_ahead)
        if closest<=radius+2 and closest<initial-.5:
            hazards.append(mob.position)
    return hazards


GUARD_APART_YARDS = 10.  # a guard with no other hostile this close is its own pull


def takeable_guard(mob, player):
    # A guard fatter than he is is still one guard: at level 11 the Scarlet
    # casters carry ~260 hit points against his 192, which a full-mana mage
    # opens with a Frostbolt and a root.
    pool = getattr(player, 'max_health', None) or getattr(player, 'health', None)
    return (mob.classification in ('normal', 'unknown') and mob.level is not None
            and pool is not None and mob.health is not None
            and mob.level <= player.level + 2 and mob.health <= 2 * pool)


def guards_stand_apart(casters, enemies):
    return all(not any(other.guid != m.guid and other.position.distance_to(m.position) <= GUARD_APART_YARDS
                       for other in enemies)
               for m in casters)


def separate_takeable_guards(driver, casters, enemies, player):
    """Ordinary guards standing apart are single fights, not a pack.

    Live 20261218-001901: walking to the spider spawn for A New Plague, the
    route stopped three times on 'route closes into unverified caster aggro
    range' at full health and mana, and the quest was retried forever.
    """
    return (bool(casters) and player is not None
            and getattr(driver, 'hunt_travel_kind', None) != 'retreat'
            and len(casters) <= 2
            and all(not any(o is not m and o.position.distance_to(m.position) <= GUARD_APART_YARDS
                            for o in enemies) for m in casters)
            and all(takeable_guard(m, player) for m in casters))


def reject_blocked_caster_route(driver,enemies,blocked_nearby,origin,path_ahead,*,player=None,log=lambda _:None):
    """Stop for an out-of-sight caster only when he could not win the fight.

    Live 20261212-215726 and earlier runs: level 14-15 Dalaran Apprentices and
    Moonrage casters, four or more levels below him, stopped Tras over and
    over because he could not see them to shoot first. He beats them easily,
    so he now walks on and fights them when they come; only a caster group he
    could not beat (an elite, or too strong or too many) still stops him.
    """
    from wotlkbuddy.questing.encounter import weak_approach_strength
    from wotlkbuddy.questing.hunt_routes import remember_pack
    from time import monotonic
    hazards=blocked_caster_hazards(enemies,blocked_nearby,origin,path_ahead)
    casters=[m for m in enemies if m.position in hazards]
    # A single blocked close guard can hide a second patrol around the bend.
    seek_angle=(getattr(driver,'forward_object_route',False) is True and player is not None
                and any((m.level or player.level)>=player.level-5 for m in casters)
                and getattr(driver,'hunt_travel_kind',None)!='retreat')
    if hazards and not seek_angle and player is not None and weak_approach_strength(player,casters):
        names=sorted({f'{getattr(m,"name",None) or m.entry} (level {m.level})' for m in casters})
        log(f'Out of sight ahead: {", ".join(names)}; weak enough to fight, so he keeps going '
            'and will fight them if they come')
        return
    # A named individual is worth walking up to, guard and all. Live
    # 20261217-035009 below Captain Vachon: twenty-two identical stops at full
    # health and mana -- 'route closes into unverified caster aggro range',
    # recover in place, re-run the same mesh approach, stop again -- because
    # the guard in front of him is a level or two above, which the winnability
    # test treats as unbeatable and nothing about the camp was ever cleared.
    # One ordinary guard on the way to a named objective is the fight to take;
    # the careful single-pull path handles it from here. A pack still stops him.
    if (hazards and player is not None
            and (isinstance(getattr(driver, 'entrance_approach_guid', None), str)
                 or getattr(driver, 'hunt_named_corridor', False) is True)
            and getattr(driver, 'hunt_travel_kind', None) != 'retreat'
            # One guard, or -- walking the operator's corridor round to the
            # named creature -- several guards standing apart, each its own
            # fight (live 20261217-210322: the tower circuit passes two Scarlet
            # Friars 22 yards apart at its south end).
            and (len(casters) == 1 or (getattr(driver, 'hunt_recorded_corridor', False) is True
                                       and guards_stand_apart(casters, enemies)))
            and all(takeable_guard(m, player) for m in casters)):
        names = ', '.join(f'{m.name or m.entry} (level {m.level})' for m in casters)
        log(f'Named objective ahead: taking {names} on the firing line one at a time '
            'rather than waiting for an approach with no guard in it')
        return
    if separate_takeable_guards(driver, casters, enemies, player):
        names = ', '.join(f'{m.name or m.entry} (level {m.level})' for m in casters)
        log(f'Out of sight ahead: {names}; each stands alone and is a fight he wins, '
            'so he walks on and takes them one at a time')
        return
    if hazards:
        names = ', '.join(f'{getattr(m, "name", None) or m.entry} (level {m.level}, '
                          f'{m.classification})' for m in casters) or 'unseen caster'
        log(f'Out-of-sight casters stop this route: {names}')
        remember_pack(driver,hazards,monotonic())
        raise LiveControlError('Unsafe encounter: route closes into unverified caster aggro range; seek a verified firing approach')


def require_safe_entrance_step(driver,enemies,origin,path,log):
    """No uncast pack may turn a checked forward leg into a face pull."""
    if not isinstance(getattr(driver,'entrance_approach_guid',None),str) or not path:
        return
    end=path[0]
    exposed=[m for m in enemies if abs(m.position.z-end.z)<=5
             and m.position.distance_to(end)<=16
             and m.position.distance_to(end)<m.position.distance_to(origin)+1]
    if len(exposed)>=3:
        log(f'Entrance guard clearance: {len(exposed)} hostiles near next step; holding for a fresh ranged-pull scan')
        raise TargetInterrupted('Entrance guard clearance: fresh Detour replan required before entering pack')


CASTER_ACQUIRE_HOLD_SECONDS = 30.0


def hold_for_unselectable_caster(candidates, driver, log):
    """A caster pack that cannot be selected is not a pack that can be pulled.

    Every tool that makes a weak walk-up survivable -- pen one caster, root
    the melee -- needs a selection first, and a root never stopped a Fireball.
    Hold once per mob, so a transient Tab failure costs a replan instead of a
    fight, while a mob that stays unselectable cannot stop travel forever.
    """
    from time import monotonic
    now = monotonic()
    near = []
    for distance, guid, entry in candidates:
        if not mob_roles.is_caster(entry):
            continue
        radius = (mob_roles.detection_yards(entry)
                  or mob_roles.default_detection_yards()) + 2.0
        if distance <= radius:
            near.append((distance, guid, entry, radius))
    if not near:
        return
    holds = getattr(driver, 'caster_acquire_holds', None)
    if holds is None:
        try:
            holds = driver.caster_acquire_holds = {}
        except AttributeError:
            holds = {}  # A driver that cannot remember holds every caster, conservatively.
    for distance, guid, entry, radius in near:
        if now - holds.get(guid, -1e9) < CASTER_ACQUIRE_HOLD_SECONDS:
            log(f'Caster {entry} still unselectable at {distance:.0f} y; '
                'advancing with reactive defense')
            return
        holds[guid] = now
        log(f'Unselectable caster {entry} at {distance:.0f} y inside its '
            f'{radius:.0f} y circle; holding for a fresh approach rather than '
            'walking into a pull we cannot control')
        raise TargetInterrupted(
            'Unselectable caster pack ahead; fresh approach required before entering')


def acquire_travel_target(state,candidates,*,awareness,driver,fresh,max_targets,pack_positions,log,weak,enemies=()):
    distance,guid,entry=candidates[0]
    try:
        return acquire_corridor_target(state,guid,entry,awareness=awareness,candidates=candidates,
            driver=driver,fresh=fresh,max_targets=max_targets,pack_positions=pack_positions,log=log,
            remember_failure=False,enemies=enemies)
    except LiveControlError as exc:
        if not weak or str(exc)!='Unsafe encounter: could not acquire exact discovered hostile GUID':
            raise
        current=fresh(state)
        hold_for_unselectable_caster(candidates,driver,log)
        log('Manageable corridor encounter: target not yet acquired; advancing on verified route for closer acquisition or defensive combat; no danger marker recorded')
        return current,None,None


def _reject_corridor_pack(log, driver, plan, player, resources, pack_positions):
    """Reject a corridor pack: wait if resource-gated, else memo and detour.

    A pack rejected only because current health/mana is low is a wait, not
    a detour: the realm links no assist for these camp entries (empty
    creature_formations, no SAI assist, no Friend aura), and the same pack
    pulls fine once resources are back (run 20261129-145939: low-mana AVOID,
    then a clean pair kill on the next pass at full mana)."""
    from wotlkbuddy.questing.hunt_routes import remember_pack
    from time import monotonic
    if plan is not None and not plan.allowed and plan.reason=='independent pull window changed; reobserve':
        log('Pull window changed; keeping the same destination and reassessing live hostiles without recording a blocked corridor')
        raise LiveControlError('Unsafe encounter: '+plan.reason)
    if (plan is not None and not plan.allowed and not hard_pack_rejection(plan,player)
            and 0 < len(plan.enemies) <= 3
            and ('health or mana too low' in plan.reason
                 or player.health < .95 * max(1, player.max_health)
                 or resources is None
                 or resources.mana < .85 * max(1, resources.max_mana))):
        log('Corridor pack rejection is resource-gated (HP '
            f'{player.health}/{player.max_health}, mana '
            f'{resources.mana if resources else 0}/'
            f'{resources.max_mana if resources else 0}); recovering '
            'before re-approach instead of abandoning the camp')
        raise LiveControlError(
            'Unsafe encounter: resource-gated corridor pack; '
            'recover and re-approach same objective')
    remember_pack(driver, ([m.position for m in plan.enemies]
                           if plan and plan.enemies else pack_positions),
                  monotonic())
    raise LiveControlError('Unsafe encounter: ' + (
        plan.reason if plan and not plan.allowed
        else 'corridor pack not fully accounted for in assessment'))


def reject_unknown_corridor(driver,unknown,origin,path_ahead):
    """Reject and remember unclassified creatures approaching the route."""
    from wotlkbuddy.questing.hunt_routes import remember_pack
    from time import monotonic
    urgent=[m for m in unknown if approaching_unknown(m,origin,path_ahead)]
    if urgent:
        remember_pack(driver,[m.position for m in urgent],monotonic())
        raise LiveControlError('Unsafe encounter: unclassified nearby object(s) on route: '+
            ', '.join(f'{m.entry} {m.guid} faction={m.faction} level={m.level} {m.position.distance_to(origin):.1f}y' for m in urgent))


def separated_corridor_candidates(candidates,enemies,unknown,origin):
    """A crowd count is not a pack: select a possible isolated outer pull.

    The live assessor must still confirm a second spatial sample before damage.
    """
    from wotlkbuddy.questing.pull_windows import isolated_window
    by_guid={e.guid:e for e in enemies}
    return [c for c in candidates if c[1] in by_guid and
            isolated_window(origin,by_guid[c[1]],enemies,enemies,unknown)]


def next_steps(origin,path,yards=15.):
    """The points of the path he reaches within `yards` of walking."""
    out,gone,at=[],0.,origin
    for point in path or ():
        gone+=at.distance_to(point)
        if gone>yards:
            break
        out.append(point)
        at=point
    return out or list((path or ())[:1])


def could_join(player,mob,steps):
    """One out of sight that may come at him on these steps: on this floor, and near enough to notice him.

    Live 20261228-041649, the same tower: level 15 and 16 Marines within 24 yards, who notice
    him at seven, and he stood on the stairs for three minutes.
    """
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.safe_rest import REACH_MARGIN,aggro_radius
    if min(abs(mob.position.z-p.z) for p in steps)>=OTHER_FLOOR:
        return False
    return (player is None or not gray_to(player,mob)
            or min(mob.position.distance_to(p) for p in steps)<=aggro_radius(player,mob)+REACH_MARGIN)


OTHER_FLOOR=5.      # yards up or down, with the way there out of sight


def corridor_pack_gate(candidates,blocked_nearby,*,awareness,assess,enemies,unknown,origin,
                       crowd_limit,weak,driver,pack_positions,detection_yards,player=None,ahead=()):
    from wotlkbuddy.questing.encounter import gray_to
    from wotlkbuddy.questing.hunt_routes import remember_pack
    from time import monotonic
    if getattr(driver,'clearing_before_patrol',False) is True:
        from wotlkbuddy.questing.encounter import guard_group
        by_guid={e.guid:e for e in enemies}
        sizes={guid:len(guard_group(player,m,enemies,origin)) for guid,m in by_guid.items()}
        options=[c for c in candidates if sizes.get(c[1]) and c[0]<=30]
        best=min(options,key=lambda c:(sizes[c[1]],c[0]),default=None)
        return ([best],1) if best else ([],0)
    known={e.guid:e for e in enemies}
    # Live 20261228-032016, the tower of Northwatch Hold: those on the floors above and
    # below him were 'a pack round the bend' and he did not set foot on the stairs.
    if ahead:
        blocked_nearby=[(d,g) for d,g in blocked_nearby
                        if g not in known or could_join(player,known[g],(origin,*ahead))]
    corridor_count=len(candidates)+sum(d<=18 for d,_ in blocked_nearby)
    # Prefer an available ranged pull. If none is available, a manageable
    # census permits the existing checked walking route around the bend.
    if weak and awareness is not None:
        return candidates,corridor_count
    allowed_count=3 if callable(assess) else crowd_limit
    if corridor_count>allowed_count:
        if awareness is not None and callable(assess):
            candidates=separated_corridor_candidates(candidates,enemies,unknown,origin)
            if candidates:
                corridor_count=len(candidates)
    if corridor_count>allowed_count:
        remember_pack(driver,pack_positions,monotonic())
        raise LiveControlError(
            f'{len(candidates)} verified hostile mobs within '
            f'{detection_yards:g}y of travel corridor; possible pack, '
            'stopping before pulling into group')
    close_behind=[guid for distance,guid in blocked_nearby if distance<=(24 if awareness is not None else 18)]
    if player is not None and awareness is not None and close_behind:
        from wotlkbuddy.questing.fight_verdict import fits
        from wotlkbuddy.questing.isolation import WEAK_ENGAGED, fair_fight
        behind=[known.get(g) for g in close_behind]
        if None not in behind and len(behind)<=WEAK_ENGAGED and (
                fair_fight(player,behind) or len(behind)>1 and all(gray_to(player,m) for m in behind) and fits(player,behind)):
            # Live 20261219-015956: two or three Ancestors far below his level
            # round the crypt stairs held him in place; they are a fight he wins.
            close_behind=[]
    if (awareness is not None or not candidates) and len(close_behind) >= 2:
        remember_pack(driver,pack_positions,monotonic())
        raise LiveControlError('Possible pack behind cave bend; holding position rather than walking into multiple hostiles')
    return candidates,corridor_count


def reject_unsafe_corridor(driver,player,enemies,unknown,origin,path_ahead,log,*,map_id=None):
    escaping=reject_patrol_corridor(driver,player,enemies,unknown,origin,path_ahead,log,map_id=map_id)
    reject_unknown_corridor(driver,unknown,origin,path_ahead)
    if escaping:
        log('Elite exclusion: outward movement only; no proactive pull')
    return escaping


def assess_selected_threat(state,driver,target_position,origin,path_ahead,log,*,map_id=None):
    reject_selected_threat(state,driver,target_position,origin,path_ahead,log,map_id=map_id)
    tactical_status(driver,'assess')


def validate_scan_budgets(detection_yards,corridor_yards,max_targets,crowd_limit):
    if not 12 <= detection_yards <= 35 or not 3 <= corridor_yards <= 20:
        raise ValueError('Invalid nearby hostile proximity bounds')
    if not 1 <= max_targets <= 10 or not 1 <= crowd_limit <= 3:
        raise ValueError('Invalid hostile scan budgets')


def spatial_corridor_candidates(enemies,origin,path_ahead,*,blocked,
                                detection_yards,corridor_yards,direct_path_clear,log,choice=None):
    """Collect route-relevant pull candidates and blocked geometry hints.

    `choice` is the isolated pull the patrol hold or isolation gate named: it
    is pulled from where he stands even off the route (patrol_hold).
    """
    candidates,blocked_nearby,pack_positions=[],[],[]
    for enemy in enemies:
        distance=enemy.position.distance_to(origin)
        corridor=distance_to_corridor(enemy.position,origin,path_ahead)
        named=enemy.guid==choice and distance<=35
        if not named and (distance>detection_yards or beyond_corridor(enemy.entry,enemy.position,origin,path_ahead,corridor_yards)):
            continue
        # A verified detour that moves away from the hostile is not a
        # reason to turn back and pull it. Reactive defense stays armed.
        if (not named and corridor>=hypot(enemy.position.x-origin.x,enemy.position.y-origin.y)-1
                and path_ahead[0].distance_to(enemy.position)>distance+1):
            continue
        pack_positions.append(enemy.position)
        if enemy.guid in blocked:
            blocked_nearby.append((distance,enemy.guid))
            continue
        if direct_path_clear is not None:
            try:
                if not direct_path_clear(origin,enemy.position):
                    blocked_nearby.append((distance,enemy.guid))
                    continue
            except (OSError,RuntimeError,ValueError,TimeoutError) as exc:
                blocked_nearby.append((distance,enemy.guid))
                log(f'Cannot verify geometry for {enemy.entry}: {exc}')
                continue
        candidates.append((distance,enemy.guid,enemy.entry))
    return candidates,blocked_nearby,pack_positions


# --fight-gray: fight gray creatures met on the way instead of running past.
FIGHT_GRAY = False


RUN_MARGIN_YARDS = 6.  # run between two looks, and the creature's own step


def harmless(player,mob):
    """Half his level or less: one Fireball. Not worth a stop even on the path."""
    from wotlkbuddy.questing.encounter import gray_to
    return gray_to(player,mob) and 2*mob.level<=player.level


def gray_reach(player,mob):
    """How near a gray creature must be before it notices him."""
    from wotlkbuddy.navigation.patrol_model import aggro_radius
    from wotlkbuddy.navigation.route_planner import PATH_FOLLOW_YARDS
    return aggro_radius(mob_roles.detection_yards(mob.entry) or 20.,mob.level,player.level)+PATH_FOLLOW_YARDS


def runs_past(player,mob,yards,quest_entries=()):
    """Keep forward held: the stationary scan would only say 'not stopping for' it.

    Live 20261225-023531: 17,000 yards of herb picking among level 5-9 mobs
    released forward 4842 times, 3.3 yards a second instead of 7.
    """
    from wotlkbuddy.questing.encounter import gray_to
    if FIGHT_GRAY or mob.entry in (quest_entries or ()) or not gray_to(player,mob):
        return False
    return harmless(player,mob) or yards>gray_reach(player,mob)+RUN_MARGIN_YARDS


def ignore_gray(player,enemies,log=lambda _:None,*,quest_entries=(),origin=None,path_ahead=()):
    """Gray mobs are too weak to block a route, so he runs past them.

    Live 20261212-215726: a level 12 Rot Hide Mystic 34 yards off the path
    stopped level 19 Tras 19 times ("route closes into unverified caster
    aggro range"). A mob that low notices him only within a few yards and
    dies in two casts; the route planner steers round them, and if one
    attacks anyway, ordinary defense answers it.

    Never a creature the current quest needs (live 20261213-031527: Moss
    Stalkers, level 13, carry the Skittering Blood and were walked past),
    and nothing at all with --fight-gray.
    """
    from wotlkbuddy.questing.encounter import gray_to
    if FIGHT_GRAY:
        return tuple(enemies)
    wanted=set(quest_entries) if isinstance(quest_entries,(tuple,list,set,frozenset)) else set()
    def on_route(e):
        # A gray still attacks inside its own (small) aggro range: walking
        # through two Giant Grizzled Bears face-pulled both and killed him.
        # Those stay route threats, to be pulled on his terms.
        if origin is None or not path_ahead or harmless(player,e):
            return False
        reach=gray_reach(player,e)
        return (e.position.distance_to(origin)<=reach
                or distance_to_corridor(e.position,origin,path_ahead)<=reach)
    skip=lambda e:gray_to(player,e) and getattr(e,'entry',None) not in wanted and not on_route(e)
    kept=tuple(e for e in enemies if not skip(e))
    if len(kept)<len(enemies):
        names=sorted({f'{getattr(e,"name",None) or e.entry} (level {e.level})'
                      for e in enemies if skip(e)})
        log(f'Not stopping for {", ".join(names)}: far below his level (they notice him only up close)')
    return kept


LOW_LEVELS=6  # this far below him counts as gray here: a camp of 13s has 14s in it


def only_low(player,enemies,candidates,behind):
    """Everything on the route gives next to no XP: no watching for a clean pull.

    Live 20261222-014157: level 20, he stood 85 seconds beside a camp of level
    12-14 Vile Fins 'waiting for patrol separation'.
    """
    from wotlkbuddy.questing.encounter import gray_to
    by_guid={e.guid:e for e in enemies}
    ids={row[1] for row in candidates}|{guid for _,guid in behind}
    def low(m):
        return gray_to(player,m) or (isinstance(m.level,int) and 0<m.level<=player.level-LOW_LEVELS
                                     and m.classification in ('normal','unknown'))
    return bool(ids) and all(g in by_guid and low(by_guid[g]) for g in ids)


def planned_step(driver,candidates,choice,enemies):
    """What the camp boundary decided a moment ago, or None: carry it out.

    Live 20261221-224123, the keep gate: the boundary named the pull, then
    this scan watched the same enemies again for up to 13 seconds and as
    often as not refused it. Deciding twice cost 57 pulls. The operator opens within
    two seconds of stopping.
    """
    if choice is not None and getattr(driver,'camp_pull_pending',None)==choice:
        row=next((c for c in candidates if c[1]==choice),None)
        if row is not None:
            return [row],[e.position for e in enemies if e.guid==choice]
    if getattr(driver,'corner_step',()) and not candidates:
        return [],[]     # stepping round a corner to where he can see them
    return None


def local_corridor_observation(state,position,path_ahead,*,driver,awareness,fresh,
                               blocked,detection_yards,corridor_yards,direct_path_clear,log):
    """Keep the current route while recovering or observing a patrol at a bend."""
    from wotlkbuddy.questing.encounter import weak_approach_strength
    from wotlkbuddy.combat.crowd_control import is_caster
    origin=position.position
    from wotlkbuddy.questing.isolation import current_choice
    from wotlkbuddy.questing.sight import in_view,shot_clear
    choice=current_choice(driver)
    relevant=lambda mob:corridor_relevant(mob,origin,path_ahead) or patrol_relevant(state.player,mob,origin) or mob.guid==choice
    previous={}
    rested=False
    watching=False
    from wotlkbuddy.questing.guard_watch import GuardWatch
    objective=(getattr(driver,'forward_object_route',False) is True and
               getattr(driver,'hunt_travel_kind',None)!='retreat' and callable(getattr(driver,'combat_position',None)))
    watch=GuardWatch(driver,position,log) if objective else None
    for sample in range(60 if watch else 6):
        state,enemies,unknown=(awareness.survey(state,position,relevant) if sample==0
                               else awareness.survey(state,position,relevant,probe=False))
        enemies=ignore_gray(state.player,enemies,log,quest_entries=getattr(driver,'active_quest_entries',()),
                            origin=origin,path_ahead=path_ahead)
        if state.player.in_combat or patrol_scan_gate(driver,state.player,enemies,unknown,
                origin,path_ahead,log,map_id=position.map_id):
            return state,enemies,unknown,[],[],[],True
        enemies=in_view(position.map_id,enemies,(origin,*path_ahead),keep=choice)
        unknown=in_view(position.map_id,unknown,(origin,*path_ahead))
        if safe_departure(driver,origin,path_ahead,enemies,unknown):
            log('Verified retreat corridor increases hostile separation; continuing with reactive defense')
            return state,enemies,unknown,[],[],[],True
        goal=getattr(driver,'entrance_approach_guid',None)
        pullable=tuple(e for e in enemies if not isinstance(goal,str) or
                       (abs(e.position.z-origin.z)<=8 and
                        (e.guid!=goal or abs(e.position.z-origin.z)<=4)))
        candidates,behind,points=spatial_corridor_candidates(pullable,origin,path_ahead,
            blocked=blocked,detection_yards=detection_yards,corridor_yards=corridor_yards,
            direct_path_clear=lambda a,b:shot_clear(position.map_id,a,b,direct_path_clear),log=log,choice=choice)
        planned=planned_step(driver,candidates,choice,enemies)
        if planned is not None:
            return state,enemies,unknown,planned[0],[],planned[1],False
        if watch and not unknown and (candidates or behind) and not only_low(state.player,enemies,candidates,behind):
            if watch.observe(enemies,candidates,behind,sample):
                if sample==59:
                    log('Patrol still present, refreshing from this position')
                    raise LiveControlError('Unsafe encounter: independent pull window changed; reobserve')
                state=fresh(state,.22)
                if state.player.in_combat:
                    return state,enemies,unknown,[],[],[],True
                where=driver.combat_position(state)
                if where.map_id!=position.map_id or where.position.distance_to(origin)>.75:
                    raise LiveControlError('Unsafe encounter: independent pull window changed; reobserve')
                continue
            if watch.ready:
                candidates=[row for row in candidates if row[1] in watch.ready]
            elif behind and driver.stationary_guards and all(d>12 and g in watch.movers for d,g,_ in candidates):
                candidates=[]
        pack=corridor_pack(enemies,points,origin)
        manageable=(not unknown and not any(is_caster(e) for e in pack)
                     and weak_approach_strength(state.player,pack))
        bend=weak_bend_step(state,enemies,unknown,points,origin,path_ahead,candidates,behind,driver,strength_only=True)
        bend_ready=bend and weak_bend_step(state,enemies,unknown,points,origin,path_ahead,candidates,behind,driver)
        recover=getattr(driver,'recover_corridor_resources',None)
        if (manageable or bend) and (candidates or behind) and callable(recover) and not (bend_ready or weaker_corridor(
                state,enemies,unknown,points,driver,origin=origin)):
            if not rest_can_help(state):
                # Live: 613 refusals in a row at full health and mana (a
                # pack of 3 with no potion or bandage). Rest cannot make a
                # potion, so this is a real unsafe pack, not a drink-first wait.
                log('Route guards are too many to fight, and he is already at full health and mana; '
                    'resting will not help, so finding another way')
                raise LiveControlError('Unsafe encounter: route pack too strong even at full health and mana')
            if rested or sample>=5:
                raise LiveControlError('Unsafe encounter: resource-gated corridor pack; recover and re-approach same objective')
            log('Manageable guards at current route: restoring health and mana here before advancing')
            state=recover(state)
            rested=True
            previous={}
            if state.player.in_combat:
                return state,enemies,unknown,[],[],[],True
            state=fresh(state)
            continue
        from wotlkbuddy.combat.controlled_recovery import wait_first_aid_ready, waits_for_first_aid
        if getattr(driver,'active_quest_entries',()) and waits_for_first_aid(state):
            state=wait_first_aid_ready(state,fresh=fresh,log=log,driver=driver)
            if state.player.in_combat:
                return state,enemies,unknown,[],[],[],True
            if sample>=5:
                raise LiveControlError('Unsafe encounter: independent pull window changed; reobserve')
            previous={}
            continue
        # Only watch when the actual route is blocked by geometry and the
        # player is pursuing an objective. No indefinite wait for static mobs.
        if (watch or candidates or not behind or not (manageable or bend) or
                not getattr(driver,'active_quest_entries',()) or sample>=5):
            break
        measured=getattr(driver,'combat_position',None)
        if not callable(measured):
            break
        current={e.guid:e.position for e in pack}
        moving=any(g in previous and p.distance_to(previous[g])>.75 for g,p in current.items())
        if previous and not moving and not watching:
            break
        if moving and not watching:
            log('Live guard patrol moving at bend; watching for a ranged pull before advancing')
            watching=True
        previous=current
        state=fresh(state,.65)
        where=measured(state)
        if where.map_id!=position.map_id or where.position.distance_to(origin)>.75:
            raise LiveControlError('Unsafe encounter: independent pull window changed; reobserve')
    return state,enemies,unknown,candidates,behind,points,False


def verified_corridor_position(state,driver,guid,entry,where,path,detection,corridor,locate,clear,log):
    """Revalidate live position against the same scope used in discovery."""
    actual=locate(state)
    origin=where.position
    measured=origin.distance_to(actual)
    height_limit=8 if isinstance(getattr(driver,'entrance_approach_guid',None),str) else 6
    from wotlkbuddy.questing.isolation import current_choice
    named=guid==current_choice(driver) and measured<=35
    # A camp sits up a slope: live 20261218-200723 refused a Neophyte 26y away
    # and 12y up eighty times. The client's range check and the cast decide.
    height_limit=max(height_limit,18) if named else height_limit
    if (abs(actual.z-origin.z)>height_limit or (not named and (measured>detection or
            beyond_corridor(entry,actual,origin,path,corridor)))):
        log(f'Scanned hostile {guid} moved outside the verified travel corridor '
            f'({measured:.0f}y, {actual.z-origin.z:+.0f}y height); deferring pull and continuing Detour')
        return None
    from wotlkbuddy.questing.sight import shot_clear
    if not corridor_geometry_clear(lambda a,b:shot_clear(getattr(where,'map_id',None),a,b,clear),origin,actual,guid,log):
        return None
    return measured


FIRING_STEP_YARDS = 14.  # a reposition for line of sight, not a walk into a camp


def short_firing_step(driver, origin, path_ahead, state, log=lambda _: None):
    """True while a few-yard step toward a named objective's line of sight runs.

    Live 20261218-000304: 'Target not in line of sight' on Captain Vachon, and
    each perimeter step of 4-12 yards that would have cleared the tower wall
    was stopped by this scan ('possible pack behind cave bend', 'route closes
    into unverified caster aggro range') -- the pack being Vachon and his
    Friar, the very fight the step was for. Four minutes, no shot.
    """
    step = getattr(driver, 'firing_step_objective', None)
    short = (isinstance(step, tuple) and not state.player.in_combat
             and all(origin.distance_to(p) <= FIRING_STEP_YARDS for p in path_ahead))
    if short:
        log('Stepping a few yards for line of sight on the objective; '
            'its guards are the fight, not a reason to hold')
    return short


def scan_and_clear_hostiles(
    *, initial: ClientTelemetry, player_position: WorldPosition,
    path_ahead: Sequence[Vec3],
    capture: Callable[[], ClientTelemetry], driver,
    target_position: Callable[[ClientTelemetry], Vec3],
    log: Callable[[str], None] = lambda _: None,
    direct_path_clear: Callable[[Vec3, Vec3], bool] | None = None,
    sleep: Callable[[float], None] = real_sleep,
    detection_yards: float = 27.,
    corridor_yards: float = 12.,
    max_targets: int = 7, crowd_limit: int = 2,
) -> ClientTelemetry:
    """Scan, stop before any crowded hostile corridor, or pull one verified mob.

    Only one target is preemptively attacked; active combat after that is
    handled by the separate reactive-defense logic with strict GUID checks.
    """
    validate_scan_budgets(detection_yards,corridor_yards,max_targets,crowd_limit)
    if not path_ahead or short_firing_step(driver,player_position.position,path_ahead,initial,log):
        return initial
    path_ahead,detection_yards,corridor_yards=entrance_scan_scope(driver,path_ahead,detection_yards,corridor_yards)
    guid=initial.player.guid
    map_id=player_position.map_id
    if not guid or initial.truncated or initial.player.dead or (
            initial.resources is None or
            initial.resources.class_token.upper()!='MAGE' or
            player_position.player_guid.lower()!=guid.lower()):
        raise LiveControlError('Verified Mage/player position required for threat scan')
    if initial.player.in_combat:
        callback=getattr(driver,'on_aggro',None)
        if callable(callback):
            return callback(initial)
        return defend_against_aggro(
            initial=initial,capture=capture,driver=driver,
            log=log,sleep=sleep)

    def guard(snapshot: ClientTelemetry):
        if (snapshot.truncated or snapshot.player.guid!=guid or
                snapshot.player.dead or snapshot.resources is None or
                driver.emergency_stop_requested() or
                not driver.wow_is_foreground()):
            raise LiveControlError('Threat scan interrupted by lost focus or player identity')
        # An active encounter always takes priority over the pre-pull HP gate.

    def fresh(before: ClientTelemetry, delay: float=.15):
        guard(before)
        sleep(delay)
        for _ in range(10):
            newer=capture()
            guard(newer)
            if newer.sequence != before.sequence:
                return newer
            sleep(.08)
        raise LiveControlError('Nearby threat scan telemetry stalled')

    def defend(state):
        callback=getattr(driver,'on_aggro',None)
        if callable(callback):
            return callback(state)
        return defend_against_aggro(initial=state,capture=capture,driver=driver,log=log,sleep=sleep)

    def finish(state):
        guard(state)
        return defend(state) if state.player.in_combat else camp_pull_made(driver,state,log)

    state=initial; guard(state)
    from wotlkbuddy.questing.patrol_hold import before_advance
    state=before_advance(driver,state,player_position,path_ahead,fresh,log)
    if state.player.health/max(1,state.player.max_health)<.30 and getattr(driver,'_withdrawing_to_rest',0) is not True:
        raise LiveControlError('Mage below 30% health out of combat; rest before advancing')
    blocked = getattr(driver, 'blocked_combat_guids', None)
    if blocked is None:
        blocked = set()
        driver.blocked_combat_guids = blocked
    # Target selection must be corroborated by GUID, reaction and measured position.
    seen: set[str]=set()
    candidates: list[tuple[float,str,int]]=[]
    blocked_nearby = []
    pack_positions = []
    awareness=getattr(driver,'awareness',None)
    if awareness is not None:
        state,enemies,unknown,candidates,blocked_nearby,pack_positions,stop=local_corridor_observation(
            state,player_position,path_ahead,driver=driver,awareness=awareness,fresh=fresh,
            blocked=blocked,detection_yards=detection_yards,corridor_yards=corridor_yards,
            direct_path_clear=direct_path_clear,log=log)
        if stop:
            return finish(state)
    else:
        for _ in range(max_targets):
            if state.player.in_combat:
                return defend(state)
            driver.chat('/targetenemy')
            state=fresh(state)
            target=state.combat_target
            current_guid=state.player.target_guid
            if not current_guid or current_guid in seen:
                break
            seen.add(current_guid)
            previously_blocked = current_guid in blocked
            if not target or not target.attackable or target.dead or target.health<=0:
                continue
            if target.reaction is None:
                raise LiveControlError('Target reaction unavailable: updated addon needed '
                                       'to safely identify aggressive mobs before aggro')
            if not 1<=target.reaction<=3:
                continue  # yellow neutral and green friendly mobs are not threats.
            if (creature_entry_from_guid(current_guid)!=target.entry_id or
                    target.entry_id<=0):
                continue
            try:
                position=target_position(state)
            except (WorldPositionError,OSError,ValueError):
                continue
            distance=player_position.position.distance_to(position)
            if (distance>detection_yards or abs(position.z-player_position.z)>6 or
                    beyond_corridor(target.entry_id,position,
                                    player_position.position,path_ahead,
                                    corridor_yards)):
                continue
            pack_positions.append(position)
            if previously_blocked:
                blocked_nearby.append((distance,current_guid))
                continue  # Still a hazard, even when excluded as a pull target.
            # Range is not line of sight. In a cave the navmesh can verify
            # whether a short direct route is blocked by rock. If so, defer
            # the pull while Detour walks around the corner; no wall-casts.
            if direct_path_clear is not None:
                try:
                    if not direct_path_clear(player_position.position, position):
                        blocked_nearby.append((distance, current_guid))
                        log(f'Hostile {current_guid}: direct ranged approach not clear; '
                            'checking other visible enemies before advancing')
                        continue
                except (OSError, RuntimeError, ValueError, TimeoutError,
                        LiveControlError) as exc:
                    log(f'Cannot verify direct cave approach for {current_guid}: '
                        f'{exc}; deferring preemptive cast')
                    continue
            candidates.append((distance,current_guid,target.entry_id))
            if len(candidates)>max(crowd_limit,3):
                break
    weak=awareness is not None and corridor_advance_allowed(state,enemies,unknown,pack_positions,
        player_position.position,path_ahead,candidates,blocked_nearby,driver,log)
    assess=getattr(driver,'assess_pull',None)
    candidates,corridor_count=corridor_pack_gate(candidates,blocked_nearby,
        awareness=awareness,assess=assess,enemies=enemies if awareness is not None else (),
        unknown=unknown if awareness is not None else (),origin=player_position.position,
        crowd_limit=crowd_limit,weak=weak,driver=driver,pack_positions=pack_positions,
        detection_yards=detection_yards,player=state.player,ahead=next_steps(player_position.position,path_ahead))
    if not candidates:
        if awareness is not None:
            require_safe_entrance_step(driver,enemies,player_position.position,path_ahead,log)
            reject_blocked_caster_route(driver,enemies,blocked_nearby,player_position.position,path_ahead,player=state.player,log=log)
        if weak and blocked_nearby:
            log('Weaker corridor pack behind geometry: advancing on verified route; defense armed')
        if state.player.target_guid:
            driver.chat('/cleartarget')
            state=fresh(state)
        return finish(state)

    if state.player.in_combat:
        return defend(state)
    if state.player.health/max(1,state.player.max_health)<.30:
        raise LiveControlError('Low health before proactive pull; rest before advancing')
    if state.resources.mana < 20:
        # Only require combat mana if there is a detected red mob ahead.
        raise LiveControlError('Mage lacks minimum mana to clear hostile travel path')
    candidates=isolation_order(driver,entrance_guard_order(driver,candidates,enemies,player_position.position,path_ahead) if awareness is not None else candidates,enemies if awareness is not None else ())
    if awareness is not None:
        log(f'Corridor pull assessment: closer acquisition allowed={weak}; '
            f'hostiles {[(e.entry,e.level,e.health,e.classification) for e in enemies]}; '
            f'HP {state.player.health}/{state.player.max_health}, mana {state.resources.mana}/{state.resources.max_mana}')
    state,chosen_guid,chosen_entry=acquire_travel_target(state,candidates,awareness=awareness,driver=driver,fresh=fresh,
        max_targets=max_targets,pack_positions=pack_positions,log=log,weak=weak,enemies=tuple(enemies) if awareness else ())
    if chosen_guid is None:
        if awareness is not None:
            require_safe_entrance_step(driver,enemies,player_position.position,path_ahead,log)
        return finish(state)
    if state.player.in_combat:
        return defend(state)
    assess_selected_threat(state,driver,target_position,player_position.position,path_ahead,log,map_id=map_id)
    target=state.combat_target
    if state.player.target_guid==chosen_guid and can_close_range(state,origin=player_position.position,
            ahead=path_ahead,target_position=target_position,candidates=candidates,blocked_nearby=blocked_nearby):
        tactical_status(driver,'range')
        log(f'Isolated hostile {chosen_guid} moved out of Fireball range; continuing checked route to close distance')
        return finish(state)
    if not verified_ranged_target(target,chosen_entry):
        if weak:
            if awareness is not None:
                require_safe_entrance_step(driver,enemies,player_position.position,path_ahead,log)
            log('Weaker corridor pack: no verified cast yet; advancing with reactive defense')
            return finish(state)
        raise LiveControlError('Preemptive target lost exact hostility/range verification')
    measured=verified_corridor_position(state,driver,chosen_guid,chosen_entry,
        player_position,path_ahead,detection_yards,corridor_yards,target_position,direct_path_clear,log)
    if measured is None:
        if awareness is not None:
            require_safe_entrance_step(driver,enemies,player_position.position,path_ahead,log)
        if state.player.target_guid and not state.player.in_combat:
            driver.chat('/cleartarget')
            state=fresh(state)
        return finish(state)
    if state.mage_buffs is None or state.mage_buffs.knows_fireball is not True:
        raise LiveControlError('Cannot preemptively fight without learned Fireball')
    log(f'Preemptive hostile {chosen_entry}, GUID {chosen_guid}, '
        f'{measured:.1f}y from player in Detour corridor; '
        'engaging before walking into aggro range')
    return assess_and_execute_corridor_pull(state,chosen_guid,chosen_entry,driver=driver,
        guard=guard,fresh=fresh,defend=defend,finish=finish,log=log,blocked=blocked,
        awareness=awareness,enemies=enemies if awareness is not None else (),
        candidates=candidates,blocked_nearby=blocked_nearby,pack_positions=pack_positions,
        corridor_count=corridor_count,crowd_limit=crowd_limit,player_position=player_position,
        path_ahead=path_ahead,target_position=target_position)


def assess_and_execute_corridor_pull(state,chosen_guid,chosen_entry,*,driver,guard,
                                     fresh,defend,finish,log,blocked,awareness,enemies,
                                     candidates,blocked_nearby,pack_positions,corridor_count,
                                     crowd_limit,player_position,path_ahead,target_position):
    """Face, assess, recover if needed, and execute a verified corridor pull."""
    face = getattr(driver, 'face_combat_target', None)
    if callable(face):
        state = face(state)
        guard(state)
        if state.player.in_combat:
            return defend(state)
        verify_turned_target(state,chosen_guid,chosen_entry)
        target=state.combat_target
    assess=getattr(driver,'assess_pull',None)
    if callable(assess):
        from wotlkbuddy.questing.ranged_spacing import make_range
        state=make_range(state,driver,awareness,chosen_guid,chosen_entry,fresh,log)
        guard(state)
        if state.player.in_combat:
            return defend(state)
        state,plan=assess_corridor_pull(driver,assess,state)
        state,plan,recovered=recover_rejected_corridor(state,plan,driver=driver,assess=assess,guard=guard,log=log)
        if state.player.in_combat:
            return defend(state)
        if recovered and state.player.target_guid!=chosen_guid:
            log('Target changed during resource recovery; refreshing corridor on next checked step')
            return finish(state)
        corridor_guids={g for _,g,_ in candidates}|{g for d,g in blocked_nearby if d<=18}
        if plan is None or not plan.allowed or (awareness is None and corridor_count>crowd_limit and not corridor_guids.issubset({m.guid for m in plan.enemies})):
            # Live 20261220-122215 at Grimson the Pale: the fight check said
            # 'clear Grimson first (1 in that fight)', and the walk took that
            # as a refusal, gave up the route and failed the quest attempt.
            from wotlkbuddy.questing.hunt_engagement import clear_named_guard
            cleared=clear_named_guard(state,plan,chosen_guid,driver=driver,fresh=fresh,
                                      defend=defend,blocked=blocked,log=log)
            if cleared is not None:
                return finish(cleared)
            _reject_corridor_pack(log, driver, plan, state.player, state.resources, pack_positions)
        target=state.combat_target
        if (plan and len(plan.enemies)==1 and state.player.target_guid==chosen_guid and
                can_close_range(state,origin=player_position.position,ahead=path_ahead,
                    target_position=target_position,candidates=candidates,blocked_nearby=blocked_nearby)):
            tactical_status(driver,'range')
            log('Approved isolated target moved out of range; advancing along checked route')
            return finish(state)
        chosen_guid,chosen_entry=assessed_damage_target(state,driver,plan,chosen_guid,chosen_entry,log)
        target=state.combat_target
        if state.player.target_guid!=chosen_guid or not verified_ranged_target(target,chosen_entry):
            raise LiveControlError('Unsafe encounter: target moved during assessment')
    return execute_preemptive_pull(state,chosen_guid,chosen_entry,driver=driver,
        fresh=fresh,defend=defend,finish=finish,blocked=blocked,log=log,
        guard_pair=callable(assess) and len(plan.enemies)==2 and plan.reason=='bounded route guard pull',
        isolate=awareness is not None and callable(assess) and len(plan.enemies)==1 and len(enemies)>1)


def assessed_damage_target(state,driver,plan,guid,entry,log):
    from wotlkbuddy.combat.crowd_control import controlled_damage_target
    primary=controlled_damage_target(state,driver,plan,guid)
    if primary is not None and primary.guid!=guid:
        log(f'Controlled encounter: deliberate damage focus changed from {guid} to {primary.guid}; continuing planned pull')
        return primary.guid,primary.entry
    return guid,entry


def client_said(state, before):
    """The game's own red error text for a cast, when a fresh one appeared.

    Live 20261219-010719: openers into the crypt 'did not verify damage' with
    no reason given; the client knows (out of line of sight, out of range).
    """
    error=getattr(state,'ui_error',None)
    if (isinstance(error,tuple) and len(error)==3 and error[2]
            and not (isinstance(before,tuple) and before[0]==error[0])):
        return f'; client error: "{error[2]}"'
    return ''


def execute_preemptive_pull(state,chosen_guid,chosen_entry,*,driver,fresh,defend,finish,blocked,log,isolate=False,guard_pair=False):
    """Shared verified opener and combat handoff for a selected damage target."""
    target=state.combat_target
    if state.player.target_guid!=chosen_guid or not verified_ranged_target(target,chosen_entry):
        raise TargetInterrupted('Preemptive opener: exact damage target or range no longer verified')
    before_hp=target.health
    before_quests = state.quests
    error_before=getattr(state,'ui_error',None)
    from wotlkbuddy.combat.runtime import selected_action
    from wotlkbuddy.questing.defense import note_opened
    ability=selected_action(state, opening=True)
    cast_action=getattr(driver,'cast_action_spell',None)
    if ability is not None and callable(cast_action):
        cast_action(state,ability.spell_id)
        note_opened(driver,chosen_guid)
        log(f'Preemptive {ability.name} via verified action key {ability.key}')
    elif callable(cast_action):
        log('No verified ready damage spell; deferring proactive pull')
        return finish(state)
    else:
        cast=getattr(driver,'cast_fireball',None)
        if callable(cast):
            cast(state)
        else:
            driver.chat('/cast Fireball')
    mid=fresh(state,.15)
    cast_ms=(mid.current_cast_remaining_ms
             if ability is not None and mid.current_cast_name==ability.name
             else mid.fireball_cast_remaining_ms)
    cast_delay=(min(2.5,max(.10,cast_ms/1000.+.02))
                if cast_ms is not None else 2.1)
    state=fresh(mid,cast_delay)
    if (guard_pair and ability is not None and state.player.target_guid==chosen_guid
            and verified_ranged_target(state.combat_target,chosen_entry)):
        from wotlkbuddy.combat.mage_tactics import haste_pair_opener
        state=haste_pair_opener(state,driver,fresh,log)
    if isolate and state.player.in_combat:
        from wotlkbuddy.combat.mage_tactics import isolate_opening_pull
        state=isolate_opening_pull(state,driver=driver,fresh=fresh,log=log,
                                   guid=chosen_guid,entry=chosen_entry)
    lost_target = False
    followed = False
    for _ in range(4):
        if state.player.in_combat:
            return defend(state)
        if state.player.target_guid != chosen_guid:
            lost_target = True
            break
        target = state.combat_target
        if target and (target.dead or target.health < before_hp):
            break
        if (not followed and ability is not None and callable(cast_action)
                and not getattr(state,'current_cast_remaining_ms',0)):
            # The opener is still in flight: start the next cast now, as a
            # player would, instead of standing still until combat registers.
            follow = selected_action(state, log=log)
            if follow is not None and verified_ranged_target(target, chosen_entry):
                followed = True
                cast_action(state, follow.spell_id)
                log(f'Follow-up {follow.name} while the opener flies (key {follow.key})')
        state = fresh(state, .2 if not followed else .45)
    if state.player.in_combat:
        return defend(state)
    target = state.combat_target
    if credited(before_quests, state.quests):
        log(f'Live kill-objective credit advanced after preemptive '
            f'attack on {chosen_guid}; continuing route')
        if state.player.target_guid and state.player.target_guid != chosen_guid:
            driver.chat('/cleartarget')
            state = fresh(state)
        return finish(state)
    if (state.player.target_guid == chosen_guid and target and
            (target.dead or target.health == 0)):
        log(f'Preemptive hostile {chosen_entry} defeated before entering combat')
        remember=getattr(driver,'remember_defeated',None)
        if callable(remember):
            remember(state)
        drain=getattr(driver,'drain_encounter_loot',None)
        if callable(drain):
            return drain(state)
        return finish(state)
    if state.player.target_guid == chosen_guid and target and (
            target.health < before_hp):
        log(f'Preemptive {chosen_guid} took verified damage; '
            'letting reactive defense handle any subsequent aggro')
        return finish(state)
    # Unknown result, not a successful kill. Never cast again at the same
    # GUID from the same firing position; navigation may move around the
    # obstruction, while reactive defense remains enabled if it attacks.
    blocked.add(chosen_guid)
    log(f'Preemptive attack on {chosen_guid} did not verify damage or credit'
        + (' (target changed)' if lost_target else '')
        + client_said(state, error_before)
        + '; excluding GUID from proactive/quest pulls this phase')
    if state.player.target_guid:
        driver.chat('/cleartarget')
        state = fresh(state)
    if state.player.in_combat:
        return defend(state)
    return finish(state)

