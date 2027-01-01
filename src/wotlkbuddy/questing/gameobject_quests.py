"""Source-verified GameObject quest objectives for the active Mage.

Uses live GameObject memory ID/XYZ, profile hotspots, Detour navigation,
WorldFrame mouseover tooltip confirmation and journal/item progress. No
arbitrary Lua or guessed screen coordinates can authorize a right-click.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from math import hypot, atan2, cos, sin, pi, isfinite
from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.questing import object_reach
from wotlkbuddy.questing.patrol_hold import replans
from wotlkbuddy.questing.worlddata import MAP_YARDS
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.recorded_clear import clear_the_way,route_to
from wotlkbuddy.questing.combat import objective_progress, realm_objective_matches
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, unsafe_route_encounter, detour_around_encounters, path_avoids_pack
from wotlkbuddy.questing.profile import QuestingProfile, condition_value
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.gameobjects import verified_visible_gameobjects
from wotlkbuddy.live.world_mouse import WorldObjectMouse, world_mouse_probe_points
from wotlkbuddy.live.world_position import verified_live_position
from wotlkbuddy.live.world_travel import validate_nav_path, follow_world_path
from wotlkbuddy.questing.quest_metadata import character_tokens
from wotlkbuddy.live.faction_catalog import faction_of
from wotlkbuddy.questing.object_prerequisites import object_name, prerequisite_for




@dataclass(frozen=True)
class ActiveGameObjectQuest:
    quest_id: int
    title: str
    profile_step: int
    objective_type: str
    object_id: int
    object_name: str
    item_id: int
    required_count: int
    hotspots: tuple[Vec3, ...]
    objective_index: int
    source_from_catalog: bool = False
    kin: tuple[int, ...] = ()       # other objects of the same name that serve as well


@dataclass(frozen=True)
class ObjectQuestReport:
    quest_id: int
    title: str
    object_id: int
    object_name: str
    interactions: int
    objectives_complete: bool
    inventory_count: int | None
    status: str

    def to_dict(self):
        data=asdict(self)
        return data


def object_entries(goal):
    return getattr(goal,'kin',()) or (goal.object_id,)


def live_objects(goal,pid):
    def observe(snap,entry):
        kinds=object_entries(goal) if entry==goal.object_id else (entry,)
        return tuple(o for one in kinds for o in verified_visible_gameobjects(snap,pid=pid,entry=one))
    return observe


def collect_object_source(spec):
    """Resolve the game object for a CollectItem objective.

    The XML's single named <GameObject> source wins. Otherwise the pinned
    loot catalog may supply exactly one named object; ambiguity or a missing
    name keeps the conservative gap contract (None) so the objective is not
    forced into the mob-drop path. Names matter because right-click
    authorization requires a tooltip name match.
    """
    gos = [src for src in spec.sources if src.kind == 'gameobject']
    if gos:
        # Several objects of one name hold the same item (two kinds of Deepmoss Eggs).
        if len({src.name for src in gos}) != 1 or not gos[0].name.strip():
            return None
        return gos[0].entry, gos[0].name, False
    from wotlkbuddy.questing.quest_loot import gameobject_sources_for_item
    catalog = gameobject_sources_for_item(spec.entry)
    if len(catalog) != 1:
        return None
    return catalog[0][0], catalog[0][1], True


def verified_object_name(spec,entry):
    names={s.name for s in spec.sources if s.kind=='gameobject' and s.entry==entry and s.name}
    return next(iter(names)) if len(names)==1 else object_name(entry)


def earlier_left(profile,definition,quest,spec,index):
    """An unfinished objective before this one, unless the QuestOrder puts that one after it."""
    later={(s.objective_type,s.entry) for s in profile.steps[index:]
           if s.kind=='objective' and s.quest_id==definition.quest_id}
    pairs=zip(definition.objectives[:definition.objectives.index(spec)],quest.objectives)
    return any(not row.done and (before.kind,before.entry) not in later for before,row in pairs)


def next_active_gameobject_quest(
    profile: QuestingProfile, snap: ClientTelemetry, *, map_id: int, rank=None, collect_only=False,
) -> ActiveGameObjectQuest | None:
    """Match source XML QuestOrder to live objective; refuse invented GO IDs."""
    if (snap.truncated or not snap.player.guid or snap.player.dead or
            snap.player.in_combat or snap.resources is None or
            snap.resources.class_token.upper() != 'MAGE' or
            faction_of(snap.resources.race_token) is None):
        raise LiveControlError('Living out-of-combat Mage required')
    quests={q.quest_id:q for q in snap.quests}
    completed={qid for qid,flag in snap.quest_completions if flag}
    eligible=[]
    for index,step in enumerate(profile.steps,1):
        if (step.kind!='objective' or not step.supported or
                step.objective_type not in ('CollectItem','UseObject') or
                step.quest_id not in quests or step.quest_id in completed):
            continue
        quest=quests[step.quest_id]
        if collect_only and step.objective_type!='CollectItem':
            continue
        if quest.complete:
            continue
        race, cls = character_tokens(snap)
        checks=[condition_value(expression,level=snap.player.level,
                 race=race,class_name=cls,map_id=map_id,
                 active_quests=set(quests),completed_quests=completed)
                for expression in step.conditions]
        if any(ok is not True for ok in checks):
            continue
        definition=next(
            (q for q in profile.quests if q.quest_id==step.quest_id),None)
        from wotlkbuddy.questing.combat import profile_journal
        from wotlkbuddy.questing.kill_order import quest_comes_later
        quest=profile_journal(definition,quest)
        if not definition or len(definition.objectives)!=len(quest.objectives):
            continue
        if quest_comes_later(definition,quest,snap.player.level):
            continue
        for spec, observed in zip(definition.objectives,quest.objectives):
            if (spec.kind!=step.objective_type or spec.entry!=step.entry or
                    spec.count!=step.count or observed.done):
                continue
            if spec.kind=='UseObject' and earlier_left(profile,definition,quest,spec,index):
                continue
            if not realm_objective_matches(spec,observed):
                continue
            progress=objective_progress(observed.description)
            if progress is not None and progress[1]!=spec.count:
                continue
            if progress is None and spec.count!=1:
                continue
            if (step.objective_type=='CollectItem' and
                    observed.kind.lower()!='item'):
                continue
            if (step.objective_type=='UseObject' and
                    observed.kind.lower() not in
                    ('object','event','item','monster','')):
                continue
            source_from_catalog = False
            if step.objective_type=='CollectItem':
                resolved=collect_object_source(spec)
                if resolved is None:
                    continue  # no single unambiguous named object
                object_id,object_name,source_from_catalog=resolved
                item_id=spec.entry
            else:
                object_id=spec.entry
                object_name=verified_object_name(spec,object_id)
                if not object_name:
                    continue  # cannot hover-confirm an unknown object
                item_id=0
            if not 0 < object_id < 2**24 or not spec.hotspots:
                continue
            candidate = ActiveGameObjectQuest(
                step.quest_id,quest.title,index,step.objective_type,
                object_id,object_name,item_id,spec.count,spec.hotspots,
                observed.index,source_from_catalog,
                tuple(s.entry for s in spec.sources if s.kind=='gameobject' and s.name==object_name))
            if rank is None:
                return candidate
            eligible.append(candidate)
    return in_order(eligible,rank)


def in_order(eligible,rank):
    """The best-ranked quest's object; of several to use for one quest, the first in the profile.

    Live 20261225-002557: the nearer prisoner of The Rescue changed with every
    fight, and for 40 minutes he walked round Durnholde from one to the other.
    """
    best=min(eligible,key=rank,default=None)
    if best is None or best.objective_type!='UseObject':
        return best
    return next(c for c in eligible if c.quest_id==best.quest_id and c.objective_type=='UseObject'
                and rank(c)[0]<=rank(best)[0])      # but not into a place he has just died at


ON_FOOT=12      # of the nearest in a straight line, how many get their walk measured


def on_foot(items,where,place,nav,map_id):
    """`items` with the shortest walk first; one no way leads to comes last.

    Live 20261227-194221, the troll chests: from the mouth of the cave he set
    out for one 60 yards off, through a wall. It is the farthest of the fifteen
    on foot, 300 yards round and past nearly everyone in there.
    """
    items=sorted(items,key=lambda item:place(item).distance_to(where))
    if len(items)<2 or nav is None or place(items[0]).distance_to(where)<=8:
        return items
    def walk(item):
        straight=place(item).distance_to(where)
        try:
            path=nav.find_path(map_id,where,place(item))
        except (OSError,ValueError,RuntimeError,TimeoutError):
            path=None
        if not path or path[-1].distance_to(place(item))>8:
            return 1e6+straight
        return max(straight,sum(a.distance_to(b) for a,b in zip(path,path[1:])))
    return sorted(items[:ON_FOOT],key=walk)+items[ON_FOOT:]


def next_object_hotspot(hotspots,visited,origin,nav=None,map_id=None):
    """A distant source hotspot is not exhausted just because it is unloaded."""
    candidates=[(i,h) for i,h in enumerate(hotspots)
                if i not in visited and h.distance_to(origin)<=MAP_YARDS]
    return next(iter(on_foot(candidates,origin,lambda pair:pair[1],nav,map_id)),None)


def recent_object_hazards(driver):
    return [p for p,at in getattr(driver,'dangerous_hunt_positions',[]) if monotonic()-at<90]


from wotlkbuddy.questing.quest_priority import needs_rest_only


CAMP_REACH=90.  # live approaches stopped at 86 y with four apprentices in view


def can_clear(driver):
    from wotlkbuddy.questing.awareness import ObjectAwareness
    return isinstance(getattr(driver,'awareness',None),ObjectAwareness)


def camp_here(driver,world,destination,tries):
    """Near enough to clear the objective's guards from outside, and in sight of it.

    Under the same roof with walls between (the keep's Dusty Shelf from its
    gate), there is nothing to clear from here: the walk in deals with what
    he meets, one fight at a time.
    """
    from wotlkbuddy.questing.sight import walled
    return (tries<3 and can_clear(driver) and world.position.distance_to(destination)<=CAMP_REACH
            and not walled(world.map_id,world.position,destination))


def leave_for_potions(state,driver,blocked):
    from wotlkbuddy.questing.fight_verdict import potions_wanted
    if blocked and potions_wanted(state,driver):
        raise EncounterRouteUnavailable('Two enemies at once hold the way and he has no healing '
                                        'potion strong enough for that fight')


def clear_object_camp(s,destination,*,map_id,sample,driver,nav,travel,capture,goal,sleep,now,log,fresh):
    """Pull the objective's guards one at a time from outside their camp."""
    from wotlkbuddy.questing.camp_clearing import clear_camp

    def walk(route,spot):
        report=travel_object_segment(list(route),destination=spot,world=sample()[1],driver=driver,
            nav=nav,travel=travel,sample=sample,goal=goal,map_id=map_id,remaining=120.,
            sleep=sleep,now=now,log=log)
        if report.stopped_reason!='complete':
            raise LiveControlError('camp firing-spot walk stopped: '+report.stopped_reason)
        return sample()[0]

    try:
        cleared=clear_camp(s,destination,map_id=map_id,sample=sample,driver=driver,nav=nav,
            capture=capture,fresh=fresh,walk=walk,log=log,now=now,
            rest=lambda st:rest_before_pack(st,driver=driver,capture=capture,log=log))
    except EncounterRouteUnavailable as exc:
        log(f'Camp clearing gave up: {exc}')
        cleared=None
    if cleared is None:
        # No planned single pull: fall back to the walker's own approach, which
        # circles for a verified firing angle. Deferring the objective here
        # gave up on the crate camp.
        log('Camp clearing: no planned pull; circling for a firing angle instead')
        return False
    return bool(cleared)


def rest_before_pack(state,*,driver,capture,log):
    """Restore health and mana in place before re-approaching a refused pack."""
    recover=getattr(driver,'recover_corridor_resources',None)
    if callable(recover):
        return recover(state)
    from time import sleep
    from wotlkbuddy.questing.sustain import maintain_mage_supplies
    log('Pack refused for resources: resting in place before re-approaching')
    maintain_mage_supplies(capture=capture,driver=driver,log=log,sleep=sleep,
                           health_goal=.95,mana_goal=.90,restock=False)
    return capture()


def guard_firing_route(state,world,driver,nav,refused,supervise,log):
    """Find a short lateral approach to a live blocker. The walker still authorizes every pull."""
    from wotlkbuddy.questing.camp_clearing import safe_route, outside_everyone, sight_line, neighbours
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    from wotlkbuddy.questing.ranged_pull import ranged_approach_clear
    origin=world.position
    player=state.player
    _,enemies,unknown=driver.awareness.survey(state,world,probe=False)
    hazards=recent_object_hazards(driver)
    if unknown or player.in_combat or player.dead:
        return None
    guards=[e for e in enemies if e.classification in ('normal','unknown')
            and e.level and 0<e.level<=player.level+2 and not unwinnable_enemy(player,e)
            and abs(e.position.z-origin.z)<=6 and e.position.distance_to(origin)<=35
            and any(e.position.distance_to(h)<=5 for h in hazards)]
    stationary=getattr(driver,'stationary_guards',set())
    if not isinstance(stationary,set):
        stationary=set()
    ordered=sorted(guards,key=lambda e:(e.guid not in stationary,neighbours(e,enemies),e.position.distance_to(origin)))
    for enemy in ordered[:2]:
        angle=atan2(origin.y-enemy.position.y,origin.x-enemy.position.x)
        for radius,offset in ((30,.24),(30,-.24),(30,0),(29,.48),(29,-.48),(26,0),(26,.24),(26,-.24),(26,.48),(26,-.48),(23,0),(23,.25),(23,-.25)):
            supervise()
            raw=Vec3(enemy.position.x+radius*cos(angle+offset),enemy.position.y+radius*sin(angle+offset),origin.z)
            try:
                spot=nav.nearest_point(world.map_id,raw)
                if (spot is None or spot.distance_to(raw)>3 or not 3<=spot.distance_to(origin)<=18
                        or spot.distance_to(enemy.position)>31 or any(spot.distance_to(p)<3 for p in refused)
                        or not outside_everyone(spot,enemies,player.level,3.)
                        or not ranged_approach_clear(nav,world.map_id,spot,enemy.position)
                        or not sight_line(nav,world.map_id,spot,enemy)):
                    continue
                path=safe_route(nav,world.map_id,origin,spot,enemies,player.level)
            except (OSError,ValueError,RuntimeError,TimeoutError):
                continue
            if (path and len(path)>1 and path[-1].distance_to(spot)<=1
                    and sum(a.distance_to(b) for a,b in zip(path,path[1:]))<=24):
                refused.append(spot)
                log(f'Moving {origin.distance_to(spot):.1f}y for a shot at {enemy.name} (level {enemy.level}), then rescanning')
                return path
    return guard_lookout(world,ordered,stationary,enemies,player,nav,refused,supervise,log)


def guard_lookout(world,guards,stationary,enemies,player,nav,refused,supervise,log):
    """Take a short checked look toward a distant fixed guard, outside aggro."""
    from wotlkbuddy.combat import mob_roles
    from wotlkbuddy.questing.camp_clearing import safe_route
    start=world.position
    for guard in guards:
        distance=guard.position.distance_to(start)
        if guard.guid not in stationary or distance<28:
            continue
        supervise()
        ratio=5./distance
        raw=Vec3(start.x+ratio*(guard.position.x-start.x),start.y+ratio*(guard.position.y-start.y),start.z)
        try:
            spot=nav.nearest_point(world.map_id,raw)
            if (not spot or spot.distance_to(raw)>1.5 or any(spot.distance_to(p)<3 for p in refused)
                    or spot.distance_to(guard.position)>distance-3):
                continue
            path=safe_route(nav,world.map_id,start,spot,enemies,player.level)
            if (not path or len(path)<2 or path[-1].distance_to(spot)>1 or
                    sum(a.distance_to(b) for a,b in zip(path,path[1:]))>7):
                continue
            # Even the full walk length must leave room for a fresh scan.
            if any(start.distance_to(m.position)<(mob_roles.detection_yards(m.entry) or 20)+10
                   for m in enemies):
                continue
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
        refused.append(spot)
        log(f'Stationary guard {guard.name} {guard.guid} out of sight, moving '
            f'{start.distance_to(spot):.1f}y to check again outside aggro range')
        return path
    return None


def recover_object_encounter(driver,nav,map_id,world,destination,*,sample,guard,log,reason=''):
    """Use remembered verified pack locations rather than walking into the same pull."""
    if 'known realm elite patrol' in reason:
        from wotlkbuddy.questing.planned_route import plan_patrol_route
        route=plan_patrol_route(nav,world,destination,driver,lambda:sample()[0],guard,log)
        if route:
            return route
    hazards=recent_object_hazards(driver)
    if not hazards:
        # Carry the stop reason: a resource-gated refusal must read as 'rest
        # and retry', not as a blocked route that parks the reward for 120s.
        raise EncounterRouteUnavailable('GameObject encounter unavailable; refreshing on next continuous cycle'
                                        + (f' ({reason})' if reason else ''))
    supervise=object_planning_guard(driver,sample,guard)
    route=detour_around_encounters(nav,map_id,world.position,destination,hazards,
        max_distance=float('inf'),guard=supervise,log=log,candidate_limit=12)
    if not route:
        raise EncounterRouteUnavailable('No safe GameObject detour; refreshing on next continuous cycle')
    return route


def object_planning_guard(driver,sample,guard):
    # A route query sends no game input. Check focus on every query but
    # avoid a slow full screenshot for every nearest/path pair.
    checked=-float('inf')
    def supervise():
        nonlocal checked
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape or focus lost during GameObject detour')
        if monotonic()-checked>=.5:
            state,_=sample()
            guard(state)
            checked=monotonic()
    return supervise


def escape_candidates(nav,map_id,origin,hazards,supervise):
    """Find retreat ground even after restarting with no recorded breadcrumbs."""
    nearest=getattr(nav,'nearest_point',None)
    if not callable(nearest):
        return
    closest=min(hazards,key=origin.distance_to)
    away=atan2(origin.y-closest.y,origin.x-closest.x)
    for radius in (30.,45.,65.):
        for offset in (0.,pi/4,-pi/4,pi/2,-pi/2,3*pi/4,-3*pi/4,pi):
            supervise()
            desired=Vec3(origin.x+radius*cos(away+offset),
                         origin.y+radius*sin(away+offset),origin.z)
            try:
                point=nearest(map_id,desired)
            except (OSError,ValueError,RuntimeError,TimeoutError):
                continue
            if (point is not None and all(isfinite(v) for v in (point.x,point.y,point.z))
                    and point.distance_to(desired)<=6):
                yield point


def object_retreat_route(driver,nav,map_id,origin,anchors,*,sample,guard,log):
    """Back out to measured ground, with a complete route away from the pack."""
    hazards=recent_object_hazards(driver)
    if not hazards:
        return None
    from itertools import chain
    supervise=object_planning_guard(driver,sample,guard)
    for point in chain(reversed(anchors),escape_candidates(nav,map_id,origin,hazards,supervise)):
        if not 18<=origin.distance_to(point)<=90:
            continue
        supervise()
        if min(point.distance_to(h) for h in hazards)<24:
            continue
        try:
            raw=nav.find_path(map_id,origin,point)
            if not raw or abs(raw[0].z-origin.z)>2.5:
                continue
            route=validate_nav_path(raw,origin,point,max_step=18.,max_distance=140)
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
        if path_avoids_pack(route,hazards,radius=20):
            log(f'Blocked GameObject corridor: turning back {origin.distance_to(point):.1f}y to verified escape ground')
            return route
    return None


from wotlkbuddy.questing.objective_clearance import objective_clearance_scope, clearance_spacing


@objective_clearance_scope
def travel_object_segment(waypoints,*,destination,world,driver,nav,travel,sample,
                          goal,map_id,remaining,sleep,now,log,held=True,trust_short=False):
    # A short path returned by Detour may still end across blocked geometry.
    # Reject it before dispatch so the caller can try a different object/hotspot.
    if len(waypoints)==2 and not nav.segment_clear(map_id,waypoints[0],waypoints[1]):
        if not (trust_short and walkable_short_leg(*waypoints)):
            raise EncounterRouteUnavailable('Short GameObject route blocked by navmesh geometry')
        log(f'Short GameObject route: the navmesh ray is blocked, but Detour runs it straight '
            f'({waypoints[0].distance_to(waypoints[1]):.1f}y on one floor); walking it with collision checks')
    return travel(waypoints,sample=sample,keyboard=getattr(driver,'keyboard',driver),
        stop_requested=driver.emergency_stop_requested,
        expected_quest_id=goal.quest_id if held else None,expected_map_id=map_id,
        max_seconds=min(600,remaining),
        can_traverse=lambda a,b:nav.segment_clear(map_id,a,b),
        progress=log,on_aggro=getattr(driver,'on_aggro',None),
        max_aggro_fights=clearance_spacing(driver,3,5),
        on_threat=getattr(driver,'scan_hostiles',None),
        waypoint_spacing=clearance_spacing(driver,18.,6.),continuous_forward=True,threat_check_yards=clearance_spacing(driver,14.,5.),
        passive_route_scan=True,
        fast_observe=getattr(driver,'fast_travel_observe',None),
        replan_path=lambda a,b:nav.find_path(map_id,a,b),sleep=sleep,now=now)


def object_leg_end(raw,world,destination,retreating):
    """Where this leg may end: a partial Detour answer that still gets nearer
    is walked, then planned again from there (live 20261213-165915: in the
    lake by Lillith's table every cycle ended 'partial path')."""
    if raw and (retreating or hypot(raw[-1].x-destination.x,raw[-1].y-destination.y)
                < hypot(world.x-destination.x,world.y-destination.y)-1):
        return raw[-1]
    return destination


def ended_there(endpoint,world,destination):
    """True when the walked way ended at its goal; False when it only came nearer and goes on from there.

    Live 20261227-061327: 2 of 2,030 yards counted as arrived, and he used the
    quest item 28 times in a wood on the other side of the zone.
    """
    left=hypot(endpoint.x-destination.x,endpoint.y-destination.y)
    if left<=15:
        return True
    if hypot(world.x-destination.x,world.y-destination.y)-left<5:
        raise EncounterRouteUnavailable('Navmesh route does not reach the quest destination (partial path)')
    return False


def approach_before_elite(legs,zones,level,log):
    """Keep a distant crossing out of the current walk. Never trim the safety zone."""
    from wotlkbuddy.questing.elite_avoidance import patrol_path_clear
    from wotlkbuddy.questing.elite_threats import gap,near_path,radius_of
    from wotlkbuddy.questing.relay_routes import distance_xy
    if len(legs)<3:
        return legs
    nearby=near_path(zones,legs,reach=None)
    if not nearby or patrol_path_clear(legs,nearby,level=level):
        return legs
    # Use only original validated waypoints. Leave room to fight, loot and
    # stop before the first blocked leg. Live and static gates still run.
    # Cover long empty stretches without forcing a replan every 36 yards.
    limit=max(36.,gap(legs[0],nearby,level)-50.)
    walked=0.
    for index,(a,b) in enumerate(zip(legs,legs[1:])):
        step=a.distance_to(b)
        if walked+step>limit or any(distance_xy(z,a,b)<radius_of(z,level)+12 for z in nearby):
            break
        walked+=step
    else:
        return legs
    if walked<8 or legs[0].distance_to(legs[index])<8:
        return legs
    if not patrol_path_clear(legs[:index+1],zones,level=level):
        return legs
    blocker=next((z for a,b in zip(legs,legs[1:]) for z in nearby
                  if distance_xy(z,a,b)<radius_of(z,level)),None)
    name=getattr(blocker,'name','') or 'Elite'
    log(f'{name} blocks a later leg. Advancing {walked:.1f}y on clear ground, then rescanning')
    return legs[:index+1]


def object_approach(legs,world,driver,log):
    from wotlkbuddy.questing.elite_avoidance import route_patrols
    from wotlkbuddy.questing.elite_threats import player_level
    from wotlkbuddy.questing.planned_route import active_plan
    if (not callable(getattr(driver,'scan_hostiles',None)) or
            getattr(driver,'hunt_patrol_watch',False) is True or
            active_plan(driver,world.map_id,world.position) is not None):
        return legs
    return approach_before_elite(legs,route_patrols(driver,world.map_id),player_level(driver),log)


def object_waypoints(raw,world,destination,staging,log,driver=None):
    from wotlkbuddy.questing.return_turnin import delivery_legs
    endpoint=object_leg_end(raw,world,destination,staging)
    if not raw or abs(raw[0].z-world.z)>2.5:
        raise LiveControlError('GameObject Detour route does not start on measured floor')
    route=validate_nav_path(raw,world.position,endpoint,max_step=18.)
    waypoints=delivery_legs(route)[0]
    if not staging:
        waypoints=object_approach(waypoints,world,driver,log)
    log(f'GameObject Detour: {len(waypoints)-1} verified legs; '
        f'{world.position.distance_to(destination):.1f}y to objective hotspot')
    return endpoint,route,waypoints


def object_sampler(capture,driver,guard,owner,held,goal,world_position,pid,map_id,anchors):
    def sample():
        snap=capture()
        if (snap.truncated or snap.player.guid!=owner or snap.player.dead
                or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('GameObject route lost verified player or focus')
        if not snap.player.in_combat:
            guard(snap)
        if held and not any(q.quest_id==goal.quest_id for q in snap.quests):
            raise LiveControlError('GameObject quest disappeared during navigation')
        opid,wp=world_position(snap)
        if opid!=pid or wp.map_id!=map_id:
            raise LiveControlError('WoW PID/map changed on GameObject route')
        if not snap.player.in_combat and anchors[-1].distance_to(wp.position)>=5:
            anchors.append(wp.position)
            del anchors[:-48]
        return snap,wp
    return sample


def clear_before_patrol(state,world,destination,driver,log):
    """Scan from here without authorizing any forward travel into the blocked route."""
    from wotlkbuddy.questing.elite_avoidance import route_patrols,patrol_path_clear
    from wotlkbuddy.questing.elite_threats import gap
    scan=getattr(driver,'scan_hostiles',None)
    if (not callable(scan) or not callable(getattr(driver,'assess_pull',None))
            or not can_clear(driver) or state.player.in_combat or state.player.dead):
        return False
    origin=world.position
    zones=route_patrols(driver,world.map_id)
    distance=hypot(destination.x-origin.x,destination.y-origin.y)
    if distance<1 or gap(origin,zones,state.player.level)<0:
        return False
    fraction=min(1.,12./distance)
    point=Vec3(origin.x+fraction*(destination.x-origin.x),
               origin.y+fraction*(destination.y-origin.y),origin.z)
    if not patrol_path_clear((origin,point),zones,level=state.player.level):
        return False
    prior=getattr(driver,'clearing_before_patrol',False)
    driver.clearing_before_patrol=True
    try:
        log('Checking for one or two guards on this side of the elite patrol')
        after=scan(state,world,(point,))
    except LiveControlError as exc:
        if not unsafe_route_encounter(str(exc)):
            raise
        log(f'No clear shot before the patrol ({exc})')
        return False
    finally:
        driver.clearing_before_patrol=prior
    return bool(set(after.recent_kills)-set(state.recent_kills))


def object_start(s,destination,pid,world_position,capture,driver,nav,guard,log,now,sleep,name=''):
    from wotlkbuddy.questing.quest_notes import on_the_way
    on_the_way(log,name or 'what the quest needs',destination)
    guard(s)
    who,world=world_position(s)
    if who!=pid:
        raise LiveControlError('WoW PID changed before GameObject navigation')
    from wotlkbuddy.questing.hearth_travel import consider_hearth
    return consider_hearth(s,world,destination,capture=capture,driver=driver,
        nav=nav,world_position=world_position,pid=pid,log=log,now=now,sleep=sleep)


POCKET_RADII=(4.,7.,10.)


def pocket_exit(nav,map_id,origin,target,*,check=lambda:None):
    """A nearby point, in plain sight, from which Detour gets much nearer the target.

    Live 20261221-171500: a Frost Nova step back put him beside a big tree in
    Silverpine, on a scrap of navmesh cut off by the trunk; every route from
    there was 'partial', and each cycle stopped at once. He can walk out the
    way he walked in: a point a few yards off with a clear ray to it and a
    real route onward is open ground.
    """
    def gap(start):
        try:
            raw=nav.find_path(map_id,start,target)
        except (OSError,ValueError,RuntimeError,TimeoutError):
            return float('inf')
        return hypot(raw[-1].x-target.x,raw[-1].y-target.y) if raw and len(raw)>=2 else float('inf')
    here=gap(origin)
    for radius in POCKET_RADII:
        for k in range(16):
            check()
            angle=2*pi*k/16
            try:
                point=nav.nearest_point(map_id,Vec3(origin.x+radius*cos(angle),origin.y+radius*sin(angle),origin.z))
                if (point is None or abs(point.z-origin.z)>2.5
                        or hypot(point.x-origin.x,point.y-origin.y)<2.5
                        or not nav.segment_clear(map_id,origin,point)):
                    continue
            except (OSError,ValueError,RuntimeError,TimeoutError):
                continue
            onward=gap(point)
            if onward<=6 or onward<here-20:
                return point
    return None


def last_step(waypoints,destination):
    return hypot(waypoints[-1].x-destination.x,waypoints[-1].y-destination.y)<=8


def waypoints_or_pocket_exit(raw,world,target,staging,log,driver,nav,check,exits):
    """(endpoint, route, waypoints, escaping): the leg on, or a step out of a mesh pocket."""
    try:
        return (*object_waypoints(raw,world,target,staging,log,driver),False)
    except LiveControlError as exc:
        point=None if exits>=2 or 'partial path' not in str(exc) else pocket_exit(
            nav,world.map_id,world.position,target,check=check)
        if point is None:
            raise
        log(f'Navmesh pocket: no route from here ({exc}); stepping '
            f'{world.position.distance_to(point):.1f}y to open ground with a route on')
        leg=(world.position,point)
        return target,leg,leg,True


def skirt_camps(driver,nav,sample,log):
    """Price an object trip's fights like an NPC or hunt trip, and go round a camp.

    Live 20261222-014157: the walk to the Dusty Shelf took the straight mesh
    path through a dozen level 12-13 Vile Fins on the lake shore: no XP, two
    deaths. Trips to NPCs and hunts already compare a way round.
    """
    def skirt(world,target,raw):
        from wotlkbuddy.questing.planned_route import crowd_route
        far=hypot(world.position.x-target.x,world.position.y-target.y)>60
        if not far or not raw or hypot(raw[-1].x-target.x,raw[-1].y-target.y)>3:
            return raw
        def calm(state):
            if state.player.in_combat:
                raise EncounterRouteUnavailable('Combat while planning the object route')
        try:
            return crowd_route(nav,world,target,raw,driver,lambda:sample()[0],calm,log) or raw
        except (OSError,ValueError,RuntimeError,TimeoutError) as exc:
            log(f'Route planner skipped for this object trip: {exc}')
            return raw
    return skirt


def object_route(nav,world,destination,alternate,recorded,skirt=lambda world,target,raw:raw):
    if alternate:
        # A way to where he can watch a patrol, or to step back, ends there and not at the object.
        # Live 20261230-043927: called 'partial' five times in 90 seconds, and the quest was given up.
        end=alternate[-1]
        return (destination if hypot(end.x-destination.x,end.y-destination.y)<=15 else end),alternate
    # A place he clears by the operator's recording is entered where that starts.
    target=recorded[0].point if recorded else destination
    return target,skirt(world,target,nav.find_path(world.map_id,world.position,target))


def clock_per_leg(now,begun=None,new_ground=40.):
    """started -> when the clock for this leg began: anew whenever he has covered new ground.

    The operator 20261226: 'where do all these stupid limits come from'. Fifteen
    minutes for a whole walk is another one that ends a trip going well.
    """
    been=[]
    def leg(position,started):
        if been and min(position.distance_to(p) for p in been)>=new_ground:
            started=now()
            if begun is not None:
                begun[0]=started    # the whole objective's clock too: live 20261228-044200 it ended a walk of 3768 yards
        been.append(position)
        return started
    return leg


def navigate_object_destination(s,destination,*,pid,world_position,capture,guard,
                                driver,nav,travel,goal,started,max_seconds,now,sleep,log,fresh,begun=None):
    """Retain the object destination after verified combat/loot displacement."""
    from wotlkbuddy.questing.return_turnin import encounter_route_failure,height_route_failure
    from wotlkbuddy.questing.height_recovery import HeightRecovery
    s,world=object_start(s,destination,pid,world_position,capture,driver,nav,guard,log,now,sleep,getattr(goal,'object_name',''))
    guard(s)
    map_id=world.map_id
    owner=s.player.guid
    recorded=route_to(map_id,destination)
    height=HeightRecovery(world.position,destination)
    held=any(q.quest_id==goal.quest_id for q in s.quests)  # a quest to take here is not held yet
    encounter_replans,alternate=0,None
    retreating=False; retreats=0
    camp_tries=0; camp_due=True; anchors=[world.position]

    sample=object_sampler(capture,driver,guard,owner,held,goal,world_position,pid,map_id,anchors)
    firing=False
    refused=[]
    rechecks=0
    pocket_exits,leg_clock=0,clock_per_leg(now,begun)      # a walk takes as long as it takes; standing still does not
    for _ in range(24):
        guard(s)
        started=leg_clock(world.position,started)
        if hypot(world.x-destination.x,world.y-destination.y)<=2.8 and abs(world.z-destination.z)<=5:
            return s
        if recorded and clear_the_way(world,destination,driver=driver,nav=nav,travel=travel,sample=sample,sleep=sleep,log=log,now=now):
            s,world=sample(); started=now(); recorded=(); continue
        if not firing and camp_due and camp_here(driver,world,destination,camp_tries):
            camp_due=False; camp_tries+=1  # again after a block: one guard left must not end the visit
            clear_object_camp(s,destination,map_id=map_id,sample=sample,driver=driver,nav=nav,
                travel=travel,capture=capture,goal=goal,sleep=sleep,now=now,log=log,fresh=fresh)
            s,world=sample(); started=now()
        remaining=max_seconds-(now()-started)
        if remaining<15:
            raise EncounterRouteUnavailable('GameObject navigation time budget exhausted; refresh next cycle')
        target,raw=object_route(nav,world,destination,alternate,recorded,skirt_camps(driver,nav,sample,log)); alternate=None
        endpoint,route,waypoints,escaping=waypoints_or_pocket_exit(raw,world,target,
            retreating or firing,log,driver,nav,object_planning_guard(driver,sample,guard),pocket_exits)
        pocket_exits+=escaping
        report=travel_or_reach(destination,world,log,lambda trust=False:travel_object_segment(waypoints,destination=target,
            world=world,driver=driver,nav=nav,travel=travel,sample=sample,goal=goal,map_id=map_id,
            remaining=remaining,sleep=sleep,now=now,log=log,held=held,trust_short=trust),
            final=last_step(waypoints,destination))
        if report is None:
            return s
        reason=report.stopped_reason
        if firing:
            firing=False
            if reason=='complete':
                s,world=sample()
                continue
        if reason=='complete' and escaping:
            s,world=sample(); continue
        if reason=='complete':
            if retreating:
                s,world=sample(); guard(s); retreating=False
                if world.position.distance_to(endpoint)>7:
                    raise EncounterRouteUnavailable('GameObject retreat endpoint not confirmed')
                alternate=recover_object_encounter(driver,nav,map_id,world,destination,
                    sample=sample,guard=guard,log=log)
                continue
            if waypoints[-1]==route[-1] and target==destination and ended_there(endpoint,world,destination):
                return fresh(s)
            s,world=sample(); guard(s)
            if world.position.distance_to(waypoints[-1])>7:
                raise LiveControlError('GameObject transit segment endpoint not confirmed')
            log('GameObject transit segment reached; continuing toward original hotspot')
            continue
        blocked=unsafe_route_encounter(reason); camp_due=camp_due or blocked
        if not blocked and not encounter_route_failure(reason) and not height_route_failure(reason):
            raise LiveControlError('GameObject navigation stopped: '+reason)
        s,world=sample(); guard(s)
        if blocked or retreating or encounter_route_failure(reason):
            encounter_replans=replans(driver,encounter_replans,world.position)
            if encounter_replans>12:
                raise EncounterRouteUnavailable('GameObject encounter replan budget exhausted')
            log(f'GameObject encounter recovery {encounter_replans}/12; retaining objective destination')
            if ('known realm elite patrol' in reason and not retreating and encounter_replans<=8
                    and clear_before_patrol(s,world,destination,driver,log)):
                s,world=sample(); continue
            if 'independent pull window changed' in reason and rechecks<3:
                rechecks+=1; log('Patrol moved, checking for a fresh pull from here')
                sleep(.45); s,world=sample(); continue
            if ('unverified caster aggro range' in reason and not retreating
                    and len(refused)<3 and can_clear(driver)):
                alternate=guard_firing_route(s,world,driver,nav,refused,
                    object_planning_guard(driver,sample,guard),log)
                if alternate:
                    firing=True; continue
            if blocked and needs_rest_only(reason):
                # Low mana in front of a pack: drink here, then re-approach.
                # Detouring around it at 74% walked straight into the same
                # Dalaran pack from another side.
                s=rest_before_pack(s,driver=driver,capture=capture,log=log)
                guard(s); s,world=sample()
                log(f'Replanning GameObject route from live XYZ ({world.x:.2f},{world.y:.2f},{world.z:.2f}) after resting')
                continue
            leave_for_potions(s,driver,blocked)
            if blocked and camp_here(driver,world,destination,camp_tries):
                continue  # clear the camp before any detour or deferral (camp_due is set)
            if blocked or retreating:
                retreating=False
                try:
                    if retreats==0 and len(anchors)==1 and any(world.position.distance_to(h)<20 for h in recent_object_hazards(driver)):
                        raise EncounterRouteUnavailable('Starting inside hostile clearance; retreat first')
                    alternate=recover_object_encounter(driver,nav,map_id,world,destination,
                        sample=sample,guard=guard,log=log,reason=reason)
                except EncounterRouteUnavailable:
                    if needs_rest_only(reason) or retreats>=2:
                        raise
                    alternate=object_retreat_route(driver,nav,map_id,world.position,anchors,
                        sample=sample,guard=guard,log=log)
                    if alternate is None:
                        raise
                    retreating=True; retreats+=1
        elif not height.record(world.position):
            raise LiveControlError('GameObject height recovery stalled')
        log(f'Replanning GameObject route from live XYZ ({world.x:.2f},{world.y:.2f},{world.z:.2f})')
    raise LiveControlError('GameObject route replan budget exhausted')


def repeatable_collection(goal):
    return goal.objective_type=='CollectItem' and goal.required_count>1


def eligible_objects(goal,state,world,observe_objects,visited_guids,preferred_guid):
    # XML hotspots guide discovery, not ownership of a repeatable source.
    # Exact live template/identity, map, range, hover and journal verification
    # remain mandatory; retain location restrictions for unique use objectives.
    options=(o for o in observe_objects(state,goal.object_id)
             if o.entry in object_entries(goal)
             and (repeatable_collection(goal) or
                  min(o.position.distance_to(h) for h in goal.hotspots)<40)
             and o.position.distance_to(world.position)<175 and o.guid not in visited_guids)
    return tuple(sorted(options,key=lambda o:(o.guid!=preferred_guid,
                                               o.position.distance_to(world.position))))


def mark_exhausted_hotspots(goal,visible_now,visited_guids,visited_hotspots):
    """Never infer a whole collection area is exhausted from one visited GUID."""
    if repeatable_collection(goal):
        return
    for i,hotspot in enumerate(goal.hotspots):
        if any(loaded.guid in visited_guids and loaded.entry in object_entries(goal)
               and loaded.position.distance_to(hotspot)<=12 for loaded in visible_now):
            visited_hotspots.add(i)


def exhausted_object_search(goal,visible,visited,blocked_hotspots,current,log):
    exact=[o for o in visible if o.entry in object_entries(goal)]
    log(f'{goal.object_name}: {current}/{goal.required_count}; '
        f'{len(exact)} exact live objects loaded, '
        f'{sum(o.guid in visited for o in exact)} already attempted; '
        'profile sweep exhausted')
    if repeatable_collection(goal) or blocked_hotspots:
        raise EncounterRouteUnavailable(
            f'{goal.object_name}: collection/search incomplete; refresh live objects and respawns next continuous cycle')
    raise LiveControlError(f'No currently observed GameObject {goal.object_id} '
                           'and no unvisited verified XML hotspots within 4000y')


def guard_object_quest(s, *, driver, guid, goal, now, started, max_seconds):
    if (driver.emergency_stop_requested() or not driver.wow_is_foreground()
            or s.truncated or s.player.guid!=guid or s.player.dead
            or s.resources is None or s.resources.class_token.upper()!='MAGE'):
        raise LiveControlError('GameObject quest changed character/focus or player died')
    if s.player.in_combat:
        raise LiveControlError('Aggro/combat detected during encounter detour')
    if now()-started>max_seconds:
        raise EncounterRouteUnavailable('GameObject objective time budget exhausted; refresh next cycle')
    if not any(q.quest_id==goal.quest_id for q in s.quests):
        raise LiveControlError('GameObject quest disappeared from journal')


def travel_or_reach(destination,world,log,travel,*,final=True):
    """The segment's report, or None when a blocked last step is already within reach.

    A short straight leg the navmesh ray calls blocked is walked anyway when
    Detour itself runs it straight on one floor (walkable_short_leg). Live
    20261220-213718: the Cantation of Manifestation behind Anastasia Hartwell,
    7.5 yards away, was 'blocked' from all eight sides and Investigate the
    Alchemist Shop was set aside after the chest had been looted.
    """
    try:
        return travel()
    except EncounterRouteUnavailable as exc:
        if within_reach_of(destination,world,exc):
            log(f'{exc}; already {world.position.distance_to(destination):.1f}y from the object, '
                'within reach to use it; not stepping closer')
            return None
        # Live 20261221-171500: a partial Detour answer 150 yards short of the
        # Dusty Shelf ended 6.6 yards away behind a big tree; the 'blocked'
        # ray was right, and walking it anyway wedged him against the trunk.
        # Only the last step to the object itself is trusted over the ray.
        if 'Short GameObject route blocked' not in str(exc) or not final:
            raise
        return travel(True)


# Live 20261220-221759: the Dalaran Crate for Border Crossings, 15.6 yards
# away on open ground he had just walked across the other way, was 'Short
# GameObject route blocked' every four seconds: the ray ends inside the
# crate. Detour's own straight leg is the evidence; the ray adds nothing at
# this range on one floor.
SHORT_TRUST_YARDS=25.


def walkable_short_leg(start,end):
    """One short straight Detour leg on one floor: no cliff, no other storey."""
    return start.distance_to(end)<=SHORT_TRUST_YARDS and abs(start.z-end.z)<=2.


def within_reach_of(destination,world,exc):
    """A blocked last step does not matter when he can already use the object.

    Live 20261220-122215: 4.8 yards from the Corpse Laden Boat, on the bank,
    the one-leg route onto it was blocked by the boat itself, and 'Short
    GameObject route blocked' repeated every four seconds until the run ended.
    Live 20270101-045611: 4.1 yards from the place to stand at the Regulator Valve, 6.6 from the valve,
    he was 'within reach' of it and stayed there, five times over.
    """
    from wotlkbuddy.questing.object_view import STAGING_YARDS, Beside
    reach=5-STAGING_YARDS if isinstance(destination,Beside) else 5
    return ('Short GameObject route blocked' in str(exc)
            and world.position.distance_to(destination)<=reach and abs(world.z-destination.z)<=3)


def object_probe_range(obj,world):
    # The pre-click check allows 5 yards; use the same threshold at arrival.
    # A terrain Z difference still matters; never probe across another floor.
    return obj.position.distance_to(world.position)<=5 and abs(obj.position.z-world.z)<=3


def approach_loaded_object(state,obj,world,*,navigate,world_position,pid,capture,guard,log,driver=None,fresh=None):
    from wotlkbuddy.questing.object_view import staging_points
    distance=obj.position.distance_to(world.position)
    log(f'Approaching {obj.entry} GUID 0x{obj.guid:016X}: {distance:.1f}y away')
    surface=object_reach.water_over(world.map_id,obj.position)
    target=obj.position if surface is None else replace(obj.position,z=surface)
    for side,staging in enumerate(staging_points(target,world.position)):
        try:
            state=navigate(state,staging)
            if surface is not None or object_probe_range(obj,world_position(state)[1]):
                break
            log(f'Object approach side {side+1}/8 ended outside probe range')
        except EncounterRouteUnavailable as exc:
            # A small object on a table: the near side may be inside the
            # furniture; try the other sides before giving it up.
            log(f'Object approach side {side+1}/8 blocked: {exc}')
            state=capture()
            guard(state)
            if object_probe_range(obj,world_position(state)[1]):
                break       # he can use it from here
    else:
        log('Object approach blocked from every side; selecting another verified object')
        return state,False
    who,at=world_position(state)
    if who!=pid or at.map_id!=world.map_id:
        raise LiveControlError('Object approach changed PID/map')
    if driver is not None:
        state=object_reach.dive(state,obj,driver=driver,world_position=world_position,fresh=fresh,log=log)
        at=world_position(state)[1]
    if object_probe_range(obj,at):
        return state,True
    log(f'Object approach ended outside probe range ({obj.position.distance_to(at.position):.1f}y, '
        f'height {abs(obj.position.z-at.z):.1f}y); selecting another exact object')
    return state,False


def after_the_cast(state,fresh,seconds):
    """The next look, once his cast bar is empty.

    Live 20261228-161552: planting a seed is a cast. He judged it after four seconds,
    stepped closer in the middle of it, and searched half a minute for a mound that was gone.
    """
    state=fresh(state,seconds)
    for _ in range(60):
        if not getattr(state,'current_cast_remaining_ms',None):
            break
        state=fresh(state,.2)
    return state


def hover_object(state,name,*,mouse,fresh,guard,there=lambda _state:True):
    """Sweep the probe points while it is there; True only after two consecutive exact tooltips."""
    for i,(x,y) in enumerate(world_mouse_probe_points()):
        guard(state)
        if i%5==4 and not there(state):
            break
        mouse.move(x,y)
        first_hover=fresh(fresh(state,.15),.15)  # the first new frame can predate the move
        if (first_hover.mouse_world_name or '').casefold()!=name.casefold():
            state=first_hover
            continue
        state=fresh(first_hover,.15)
        if (state.mouse_world_name or '').casefold()==name.casefold():
            from wotlkbuddy.live.world_mouse import steady_hover
            state,steady=steady_hover(state,name,fresh=fresh)
            if steady:
                return state,True
    return state,False


def face_object(state,obj,*,capture,driver,world_position,guard,log):
    """Turn to face the object before probing the screen for it (best effort)."""
    from wotlkbuddy.live.face_point import face_point
    keyboard=getattr(driver,'keyboard',None)
    if keyboard is None or not hasattr(keyboard,'key_down'):
        return state
    try:
        faced=face_point(obj.position,capture=capture,keyboard=keyboard,
                         position=lambda s:world_position(s)[1],
                         stop_requested=driver.emergency_stop_requested)
    except (LiveControlError,KeyError,ValueError) as exc:
        log(f'Could not turn to face the object first: {exc}')
        return state
    guard(faced)
    return faced


def collect_object_loot(state,*,driver,fresh):
    from wotlkbuddy.questing.bag_pressure import require_activity_space, MIN_PULL_FREE_SLOTS
    if state.loot_open is True and (state.loot_count or 0)>0:
        for slot in range(min(16,state.loot_count),0,-1):
            if state.loot_open is not True or not state.loot_count:
                break
            prior=state.loot_count
            driver.chat(f'/run LootSlot({slot})')
            state=fresh(state)
            if (state.loot_open is True and
                    state.loot_count is not None and
                    state.loot_count>=prior):
                if state.resources.free_bag_slots<MIN_PULL_FREE_SLOTS:
                    driver.chat('/run CloseLoot()')
                    state=fresh(state)
                    require_activity_space(state, 'ground-object loot')
                raise LiveControlError(
                    'GameObject loot slot not cleared; bags may be full')
    return state


@object_reach.comes_up_again
def execute_gameobject_quest(
    *, goal: ActiveGameObjectQuest, pid: int,
    capture: Callable[[], ClientTelemetry], driver, nav,
    max_seconds: float = 900, max_interactions: int = 18,
    sleep: Callable[[float], None] = real_sleep,
    now: Callable[[], float] = monotonic,
    log: Callable[[str], None] = lambda _: None,
    world_position: Callable | None = None,
    observe_objects: Callable | None = None,
    mouse=None, travel: Callable = follow_world_path,
) -> ObjectQuestReport:
    """Complete a single profile-backed GameObject objective, then stop.

    The caller handles quest hand-in and safe-vendor detours after objectives
    complete. The target must be a DOUBLE observed live game object with the
    exact source template ID, never a hotspot or unverified tooltip alone.
    """
    if not 60 <= max_seconds <= 3600 or not 1 <= max_interactions <= 40:
        raise ValueError('Bounded GameObject limits required')
    world_position=world_position or (lambda snap:verified_live_position(snap,pid=pid))
    observe_objects=observe_objects or live_objects(goal,pid)
    mouse=mouse or WorldObjectMouse(pid=pid)
    begun=[now()]       # anew with all new ground he covers: walking there is not standing still
    first=capture()
    guid=first.player.guid
    if not guid or not nav.ping():
        raise LiveControlError('Player GUID/navmesh unavailable for objects')
    interacted=0
    visited_guids: set[int]=set()
    visited_hotspots: set[int]=set()
    blocked_hotspots: set[int]=set()
    # Failed clicks are not successful interactions. Keep the exact GO GUID
    # selected for at most two shorter, measured local approaches before
    # abandoning that instance. Do not walk to another box immediately.
    local_approaches: dict[int,int] = {}
    stepped_back: set[int] = set(); stood: dict = {}
    preferred_guid: int | None = None
    no_progress=0

    def guard(s):
        guard_object_quest(s,driver=driver,guid=guid,goal=goal,now=now,
                           started=begun[0],max_seconds=max_seconds)

    def fresh(s,delay=.58):
        guard(s)
        sleep(delay)
        for _ in range(6):
            nxt=capture()
            guard(nxt)
            if nxt.sequence!=s.sequence:
                return nxt
            sleep(.2)
        raise LiveControlError('GameObject hover/quest telemetry stalled')

    def journal(s):
        quest=next(q for q in s.quests if q.quest_id==goal.quest_id)
        objective=next((q for q in quest.objectives if
                        q.index==goal.objective_index),None)
        if objective is None:
            raise LiveControlError('GameObject objective index changed')
        return quest,objective

    def count(s):
        quest,objective=journal(s)
        nums=objective_progress(objective.description)
        if nums is None:
            if goal.required_count!=1:
                raise LiveControlError('Multicount object journal has no progress counter')
            return (1 if quest.complete or objective.done else 0)
        if nums[1]!=goal.required_count or not 0<=nums[0]<=nums[1]:
            raise LiveControlError('GameObject journal count/required mismatch')
        return nums[0]

    def navigate(s, destination):
        return navigate_object_destination(s,destination,pid=pid,world_position=world_position,
            capture=capture,guard=guard,driver=driver,nav=nav,travel=travel,
            goal=goal,started=begun[0],max_seconds=max_seconds,now=now,sleep=sleep,
            log=log,fresh=fresh,begun=begun)

    def local_approach(s, obj):
        """Move a measured ~1 yard closer to the SAME observed GO.

        A visible mouseover tooltip proves object identity, not interaction
        range. Unlike normal long-distance navigation, this recovery asks
        Detour to clear the short world-space segment, uses a 1.0-yard
        arrival tolerance with obstacle recovery disabled, and verifies the
        player's new XYZ + original GO GUID before allowing another click.
        """
        used=local_approaches.get(obj.guid,0)
        if used>=2:
            log(f'GO {obj.guid:016X}: local approach budget exhausted (2)')
            return s,False
        opid,before=world_position(s)
        if opid!=pid:
            raise LiveControlError('WoW process changed during local GO approach')
        matching=tuple(
            candidate for candidate in observe_objects(s,goal.object_id)
            if candidate.guid==obj.guid and
               candidate.entry in object_entries(goal) and
               candidate.position.distance_to(obj.position)<=.5)
        if len(matching)!=1:
            log('Previously clicked GameObject disappeared or moved; '
                'cannot safely nudge toward it')
            return s,False
        dx=obj.position.x-before.x
        dy=obj.position.y-before.y
        distance=hypot(dx,dy)
        height=abs(before.z-obj.position.z)
        if not 2.0<distance<=5.0 or height>2.0:
            log(f'No safe closer approach for GO {obj.guid:016X}: '
                f'XY={distance:.2f}y, Z difference={height:.2f}y')
            return s,False
        # The endpoint is at least ~1.2 yards from the GO, and no more
        # than 2.0 yards from the measured player. No object crossing.
        # If Detour blocks a 2-yard segment, check a shorter 1.7 or 1.4
        # yard segment. The first 1 yard may be clear even when the full
        # proposal crosses a wall, so avoid abandoning the GO prematurely.
        stride=min(2.0,distance-1.2)
        legs=None
        for proposal in dict.fromkeys(
                (round(stride,2),round(min(1.7,stride),2),
                 round(min(1.4,stride),2))):
            if proposal < 1.35:
                continue  # 1.0y arrival tolerance would make no progress
            destination=Vec3(
                before.x+dx/distance*proposal,
                before.y+dy/distance*proposal,
                before.z+(obj.position.z-before.z)*(proposal/distance))
            try:
                if not nav.segment_clear(
                        before.map_id,before.position,destination):
                    continue
                raw=nav.find_path(before.map_id,before.position,destination)
                candidate=validate_nav_path(
                    raw,before.position,destination,max_distance=6)
                path_length=sum(a.distance_to(b)
                                for a,b in zip(candidate,candidate[1:]))
                if path_length<=3.5:
                    legs=candidate
                    stride=proposal
                    break
            except (RuntimeError,OSError,ValueError,TimeoutError,LiveControlError) as exc:
                log(f'GO {obj.guid:016X}: Detour rejected '
                    f'{proposal:.2f}y closer proposal: {exc}')
        if legs is None:
            log(f'GO {obj.guid:016X}: Detour blocks close-range '
                'forward approach (2.0/1.7/1.4y proposals); not moving blindly')
            return s,False
        log(f'GO {obj.guid:016X}: no quest credit, approaching same box '
            f'closer ({distance:.2f}y XY, step <=2.0y, '
            f'attempt {used+1}/2)')
        kb=getattr(driver,'keyboard',driver)
        def sample():
            snap=capture()
            if snap.player.in_combat:
                if snap.truncated or snap.player.guid != guid or snap.player.dead:
                    raise LiveControlError('Local GO route lost character during aggro')
            else:
                guard(snap)
            sample_pid,sample_pos=world_position(snap)
            if sample_pid!=pid:
                raise LiveControlError('WoW process changed during local GO step')
            return snap,sample_pos
        report=travel(
            legs,sample=sample,keyboard=kb,
            stop_requested=driver.emergency_stop_requested,
            expected_quest_id=goal.quest_id,expected_map_id=before.map_id,
            max_seconds=min(45,max(15,max_seconds-(now()-begun[0]))),
            arrival_yards=1.0,max_recoveries=0,
            can_traverse=lambda a,b:nav.segment_clear(before.map_id,a,b),
            progress=log, on_aggro=getattr(driver, 'on_aggro', None), on_threat=getattr(driver, 'scan_hostiles', None),sleep=sleep,now=now)
        if report.stopped_reason!='complete':
            log('Same-GO local approach stopped: '+report.stopped_reason)
            return s,False
        current=fresh(s)
        latest_pid,after=world_position(current)
        if latest_pid!=pid or after.map_id!=before.map_id:
            raise LiveControlError('WoW map/PID changed after close-range step')
        actual=hypot(obj.position.x-after.x,obj.position.y-after.y)
        moved=hypot(after.x-before.x,after.y-before.y)
        if moved>3.0 or abs(after.z-before.z)>2.0:
            raise LiveControlError('Close-range correction moved unexpectedly far')
        if distance-actual<.35:
            log(f'GO {obj.guid:016X}: forward step gave insufficient '
                f'closer progress ({distance:.2f} -> {actual:.2f}y)')
            return current,False
        after_object=tuple(
            candidate for candidate in observe_objects(current,goal.object_id)
            if candidate.guid==obj.guid and
               candidate.entry in object_entries(goal) and
               candidate.position.distance_to(obj.position)<=.5)
        if len(after_object)!=1:
            log('GO not present after close-range step; '
                'will not interact with a replacement')
            return current,False
        local_approaches[obj.guid]=used+1
        log(f'Same GO verified after closer approach: '
            f'{distance:.2f} -> {actual:.2f}y XY; '
            'rechecking tooltip and quest credit')
        return current,True

    from wotlkbuddy.questing.bag_pressure import require_activity_space
    guard(first)
    require_activity_space(first, 'ground-object work')
    log(f'Quest {goal.quest_id} [{"GATHER" if goal.objective_type=="CollectItem" else "INTERACT"}]: '
        f'{goal.title} — {goal.object_name} (GO {goal.object_id}), '
        f'{count(first)}/{goal.required_count}')
    state=first
    if goal.item_id:
        driver.chat(f'/wbttrack {goal.item_id}')
        state=fresh(state)
        if (state.tracked_item_id!=goal.item_id or
                state.tracked_item_count is None):
            raise LiveControlError('Cannot verify tracked source quest item; '
                                   'updated WoW addon /reload required')
        # 3.3.5a GetItemInfo(itemId) may be uncached BEFORE the first
        # object yields its quest item. Numeric inventory tracking still
        # proves the item ID; accept an uncached name only if the real
        # journal has exactly one objective with this XML count.
        if state.tracked_item_name:
            goal=object_reach.the_row_of(goal,state)
        elif len(journal(state)[0].objectives)!=1:
            raise LiveControlError(
                'Item name uncached and multiple journal objectives; '
                'cannot safely bind item ID to quest credit')
    if state.mouse_world_name is None:
        raise LiveControlError('GameObject hover telemetry unavailable; '
                               'reinstall updated addon and /reload')
    prereq=prerequisite_for(goal.quest_id,goal.object_id)
    if prereq is not None and not prereq.item_in_bags(state):
        raise LiveControlError(
            f"{prereq.object_name} requires source-confirmed {prereq.item_name} "
            f"item {prereq.item_id}. Collect from {prereq.source_name} "
            f"NPC {prereq.source_entry} first.")
    for iteration in range(max_interactions*5):
        state=fresh(state)
        current=count(state)
        if journal(state)[0].complete or current>=goal.required_count:
            if goal.item_id and (state.tracked_item_id!=goal.item_id or
                                 state.tracked_item_count is None or
                                 state.tracked_item_count<goal.required_count):
                raise LiveControlError('Journal complete without verified item inventory')
            return ObjectQuestReport(
                goal.quest_id,goal.title,goal.object_id,goal.object_name,
                interacted,True,
                state.tracked_item_count if goal.item_id else None,
                'objectives_complete')
        require_activity_space(state, 'ground-object work')
        if interacted>=max_interactions:
            raise LiveControlError('GameObject interaction limit reached')
        opid,world=world_position(state)
        if opid!=pid:
            raise LiveControlError('WoW process changed during object selection')
        options=eligible_objects(goal,state,world,observe_objects,visited_guids,preferred_guid)
        if preferred_guid is None: options=on_foot(options,world.position,lambda o:o.position,nav,world.map_id)
        if preferred_guid is not None and not any(
                o.guid==preferred_guid for o in options):
            log('Previously selected box is no longer loaded; '
                'choosing another profile-confirmed object')
            preferred_guid=None
        if not options:
            mark_exhausted_hotspots(goal,observe_objects(state,goal.object_id),visited_guids,visited_hotspots)
            unexplored=next_object_hotspot(goal.hotspots,visited_hotspots|blocked_hotspots,world.position,nav,world.map_id)
            if unexplored is None:
                exhausted_object_search(goal,observe_objects(state,goal.object_id),
                    visited_guids,blocked_hotspots,current,log)
            i,spot=unexplored
            log(f'No loaded GameObject yet; travelling to XML hotspot {i+1}/{len(goal.hotspots)}')
            try:
                state=navigate(state,spot)
            except EncounterRouteUnavailable as exc:
                blocked_hotspots.add(i)
                log(f'Hotspot {i+1} temporarily blocked: {exc}; selecting another verified hotspot')
                state=capture()
                guard(state)
                continue
            visited_hotspots.add(i)
            continue
        obj=options[0]
        if not object_probe_range(obj,world):
            state,ready=approach_loaded_object(state,obj,world,navigate=navigate,
                world_position=world_position,pid=pid,capture=capture,guard=guard,log=log,driver=driver,fresh=fresh)
            if not ready:
                visited_guids.add(obj.guid)
                preferred_guid=None
                continue
        require_activity_space(state, 'ground-object work')
        # Refresh exact coordinates after movement or defensive combat.
        loaded=observe_objects(state,goal.object_id)
        if not any(o.guid==obj.guid and
                   o.position.distance_to(obj.position)<=.5
                   for o in loaded):
            visited_guids.add(obj.guid)
            continue
        state=face_object(state,obj,capture=capture,driver=driver,world_position=world_position,guard=guard,log=log)
        log(f'Probing on-screen {goal.object_name} (GO {goal.object_id}, GUID 0x{obj.guid:016X})')
        state,verified_hover=hover_object(state,goal.object_name,mouse=mouse,fresh=fresh,guard=guard,
            there=lambda s:any(o.guid==obj.guid for o in observe_objects(s,goal.object_id)))
        if not verified_hover and obj.guid not in stepped_back:
            from wotlkbuddy.questing.object_view import step_back_for_view
            stepped_back.add(obj.guid)
            state,moved=step_back_for_view(state,obj.position,driver=driver,nav=nav,
                map_id=world.map_id,world_position=world_position,fresh=fresh,sleep=sleep,log=log)
            if moved:
                preferred_guid=obj.guid
                continue
        if not verified_hover:
            state,moved=local_approach(state,obj)
            if not moved:
                state,moved=object_reach.other_side(state,obj,stood,navigate=navigate,
                    world_position=world_position,reachable=object_probe_range,log=log)
            if moved:
                preferred_guid=obj.guid
                log('Retrying hover confirmation on the same GO after '
                    'a measured closer approach')
                continue
            visited_guids.add(obj.guid)
            preferred_guid=None
            log(f'Unable to hover-confirm visible {goal.object_name} '
                'after bounded close-range recovery; trying another box')
            continue
        # Last pre-click checks: matching GO still nearby; same quest and
        # item tracking still active. The *only* authorized click is after
        # this 3-way match (profile entry, live GO, live WorldFrame tooltip).
        opid,where=world_position(state)
        confirmed=observe_objects(state,goal.object_id)
        if (opid!=pid or not any(
                o.guid==obj.guid and o.position.distance_to(where.position)<=5
                for o in confirmed)):
            raise LiveControlError('GameObject moved/disappeared before click')
        require_activity_space(state, 'ground-object work')
        before_count=count(state)
        before_item=(state.tracked_item_count if goal.item_id else None)
        if prereq is not None:
            # Live runs confirmed that right-clicking the verified object
            # with the item in bags completes the objective. An earlier
            # /run UseItemByName(...) caused a protected-action warning and
            # did not advance the journal, so avoid that insecure Lua action.
            # Never click into an unrelated pending ground-target cursor.
            if state.spell_targeting is True:
                raise LiveControlError(
                    f'Unexpected spell-targeting cursor before {prereq.object_name} '
                    'interaction; refusing to click blindly')
            log(f"Right-clicking verified {prereq.object_name} with "
                f"{prereq.item_name} in bags (no Lua item-use macro)")
        mouse.right_click()
        interacted+=1
        # Mark the GO visited only AFTER confirming objective credit or
        # exhausting its bounded local recovery. An attempted click can
        # silently fail because the object is visible but out of range.
        state=fresh(state,.9)
        state=collect_object_loot(state,driver=driver,fresh=fresh)
        for _ in range(5):
            if count(state)>before_count or journal(state)[0].complete:
                if goal.item_id and (
                        state.tracked_item_id!=goal.item_id or
                        state.tracked_item_count is None or
                        state.tracked_item_count<=before_item):
                    raise LiveControlError(
                        'Object quest journal advanced without tracked inventory credit')
                no_progress=0
                visited_guids.add(obj.guid)
                preferred_guid=None
                log(f'{goal.object_name}: journal progress '
                    f'{before_count}->{count(state)}/{goal.required_count}')
                break
            state=after_the_cast(state,fresh,.65)
        else:
            require_activity_space(state, 'ground-object work')
            no_progress+=1
            from wotlkbuddy.questing.hunt_attack import last_error
            log(f'Interaction with GO {goal.object_id} GUID '
                f'0x{obj.guid:016X} yielded no verified quest credit{last_error(state)}; '
                'checking short approach before abandoning this box')
            if no_progress>=5:
                raise LiveControlError(
                    'Five GameObject clicks without quest credit; '
                    'stopping before repeated unsafe interactions')
            state,moved=local_approach(state,obj)
            if moved:
                preferred_guid=obj.guid
                continue
            visited_guids.add(obj.guid)
            preferred_guid=None
            log('Object click remained uncredited and safe local approach '
                'is unavailable/exhausted; trying another verified box')
    raise LiveControlError('GameObject hotspot/interaction budget exceeded')
