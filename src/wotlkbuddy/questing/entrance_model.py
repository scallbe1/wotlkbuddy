"""Remember connected terrain and measured progress toward a required enemy."""
from dataclasses import dataclass, field
from math import atan2, cos, sin, pi
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.proxy import near_way
from wotlkbuddy.questing.hunt_routes import (
    EncounterRouteUnavailable, recoverable_hunt_failure, unsafe_route_encounter, encounter_displaced_route,
    path_avoids_pack)
from wotlkbuddy.questing.rejected_encounters import recent_rejection, rejected_route_hazards
from wotlkbuddy.questing.encounter_readiness import CapabilityBlockedEncounter
from wotlkbuddy.questing.hunt_height_staging import floats_above
from wotlkbuddy.questing.kill_order import put_off
from wotlkbuddy.questing.ranged_pull import ranged_approach_clear
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path, route_reuses_collision


@dataclass
class EntranceMemory:
    map_id: int
    entry: int
    guid: str
    target: Vec3
    reached: list = field(default_factory=list)
    blocked_edges: list = field(default_factory=list)
    offered: list = field(default_factory=list)
    steps: int = 0
    last_remaining: float | None = None
    pending_path: tuple = ()
    threat_edges: list = field(default_factory=list)
    withdrawals: int = 0
    turned_back: int = 0    # times in a row an encounter stopped him where he stood

    def confirm(self,origin,place):
        if not self.reached:
            self.reached.append(origin)
        # Of late, not ever: live 20261228-041649 he climbed the same tower a second time, all
        # of it ground he knew, and was counted out half way.
        if all(place.distance_to(p)>NEW_GROUND_YARDS for p in self.reached[-IDLE_STEPS:]):
            self.steps=0        # no count of steps ends a climb that gets on
        self.reached.append(place)
        del self.reached[:-200]
        self.turned_back=0

    def reject(self,start,end,approach_start=None):
        if start.distance_to(end)>.2:
            heading_from=start
            if abs(start.x-end.x)+abs(start.y-end.y)<.5 and approach_start is not None:
                heading_from=approach_start
            self.blocked_edges.append((start,atan2(end.y-heading_from.y,end.x-heading_from.x)))
            del self.blocked_edges[:-24]


    def defer_threat_edge(self,start,end):
        """Transient tactical veto, never permanent physical collision data."""
        self.threat_edges.append((monotonic()+30.,start,atan2(end.y-start.y,end.x-start.x)))
        del self.threat_edges[:-8]

    def avoidance_edges(self):
        stamp=monotonic()
        self.threat_edges[:]=[row for row in self.threat_edges if row[0]>stamp]
        return self.blocked_edges+[(start,heading) for _,start,heading in self.threat_edges]


def verified_path(nav,map_id,start,end):
    """Require real start/end floor and a complete mesh connection."""
    try:
        raw=near_way(nav)(map_id,start,end)
        if (not raw or raw[0].distance_to(start)>2.5 or
                abs(raw[0].z-start.z)>1.5 or raw[-1].distance_to(end)>2.5):
            return ()
        return validate_nav_path(raw,start,end,max_distance=160,max_step=5)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return ()


def path_length(path):
    return sum(a.distance_to(b) for a,b in zip(path,path[1:]))


def choose_route(nav,where,memory,check,*,failed_positions=(),log=lambda _:None):
    """Find a connected route, using alternate entrance waypoints when blocked."""
    start=where.position
    target=memory.target
    edges=memory.avoidance_edges()
    def viable(path):
        if len(path)<2 or route_reuses_collision(path,edges):
            return False
        if not path_avoids_pack(path,failed_positions,radius=8.):
            log('Assault route rejected: revisits a recorded fatal approach; seeking different access')
            return False
        return True
    check()
    if memory.pending_path and memory.pending_path[0].distance_to(start)<=3:
        retained=(start,*memory.pending_path[1:])
        if viable(retained):
            return retained
    direct=verified_path(nav,where.map_id,start,target)
    if viable(direct):
        return direct
    candidates=[]
    for radius in (18.,32.,46.):
        for i in range(8):
            check()
            angle=i*pi/4
            desired=Vec3(target.x+radius*cos(angle),target.y+radius*sin(angle),start.z)
            try:
                via=nav.nearest_point(where.map_id,desired)
                if via is None or via.distance_to(desired)>5 or start.distance_to(via)<5:
                    continue
            except (OSError,ValueError,RuntimeError,TimeoutError):
                continue
            first=verified_path(nav,where.map_id,start,via)
            check()
            second=verified_path(nav,where.map_id,via,target)
            if not first or not second:
                continue
            path=first+second[1:]
            if path_length(path)<=160 and viable(path):
                candidates.append(path)
        if candidates:
            break
    if candidates:
        return min(candidates,key=path_length)
    # A mesh seam can hide the final room while still exposing usable stairs.
    # Never call a partial stage arrival; replan from its measured endpoint.
    from wotlkbuddy.questing.camp_access import local_floor_access,plan_floor_access
    if local_floor_access(start,target):
        prefix=plan_floor_access(nav,where,target,visited=memory.reached,
            hazards=failed_positions,guard=check)
        if viable(prefix):
            return prefix
    return ()


def access_sections(path):
    """Describe consecutive mesh legs by cumulative distance and grade."""
    sections=[]
    distance=0.
    for a,b in zip(path,path[1:]):
        run=((b.x-a.x)**2+(b.y-a.y)**2)**.5
        length=a.distance_to(b)
        distance+=length
        grade=(b.z-a.z)/max(run,.01)
        sections.append((distance,b,grade))
    return sections


def next_stage(path,target):
    """Advance along the connected route, including bends away from the target."""
    chosen=None
    for distance,b,grade in access_sections(path):
        if b.distance_to(target)<2.5:
            break
        if distance>10 or (chosen is not None and abs(grade)>.35):
            break
        if path[0].distance_to(b)>=1.8:
            chosen=b
    return chosen


def ready_position(nav,where,memory):
    pos=where.position
    if not 2.5<=pos.distance_to(memory.target)<=35 or abs(pos.z-memory.target.z)>6:
        return False
    if any(pos.distance_to(p)<4 for p in memory.offered):
        return False
    try:
        return ranged_approach_clear(nav,where.map_id,pos,memory.target)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return False


def nearby_selected_target(state, targets, where, memory):
    """Allow a close, verified target a normal guarded pull before path recovery.

    Spell range is not proof of LOS; the ordinary attack executor still
    verifies damage and performs bounded LOS recovery. Never retry the same
    already-offered firing position for the same GUID.
    """
    t = state.combat_target
    if not t or not t.attackable or t.dead or t.fireball_in_range is not True:
        return None
    target = next((m for m in targets if m.guid == state.player.target_guid
                   and m.entry == t.entry_id), None)
    if target is None or where.position.distance_to(target.position) > 12:
        return None
    if abs(where.position.z - target.position.z) > 4:
        return None
    if memory and memory.guid == target.guid and any(
            where.position.distance_to(p) < 4 for p in memory.offered):
        return None
    return target


def withdrawal_route(nav,where,memory,hazards):
    """Return to measured approach ground using a newly validated route."""
    origin=where.position
    if memory.map_id!=where.map_id or memory.withdrawals>=2:
        return ()
    for point in reversed(memory.reached):
        if not 5<=origin.distance_to(point)<=45:
            continue
        if point.distance_to(memory.target)<origin.distance_to(memory.target)+3:
            continue
        path=verified_path(nav,where.map_id,origin,point)
        if (path and path_length(path)<=65 and
                path_avoids_pack(path,hazards,radius=15.) and
                not route_reuses_collision(path,memory.blocked_edges)):
            return path
    return ()


def withdraw_entrance(terrain,state,where,*,routes,world_position,navigate,nav,driver,awareness,rows,log):
    """Bounded out-of-combat withdrawal; keep the required spawn committed."""
    from wotlkbuddy.questing.hunt_retry import tactical_navigate
    from wotlkbuddy.live.world_position import passive_creature, observed_race_token
    memory=terrain.entrance
    if memory is None or memory.entry not in driver.active_quest_entries or state.player.in_combat:
        return False
    race=observed_race_token(state)
    hazards=list(rejected_route_hazards(driver,where.map_id))
    hazards.extend(m.position for m in rows if m.health!=0 and
                   not passive_creature(m,race_token=race))
    path=withdrawal_route(nav,where,memory,hazards)
    if not path:
        return False
    current=awareness.capture()
    awareness._guard(current,state.player.guid)
    _,measured=world_position(current)
    if current.player.in_combat or measured.map_id!=where.map_id or measured.position.distance_to(where.position)>1.5:
        return True
    memory.withdrawals+=1
    memory.pending_path=()
    log(f'Committed assault: withdrawing {path_length(path):.1f}y to previously traversed ground; retaining entry {memory.entry}')
    try:
        result=tactical_navigate(driver,navigate,current,path[-1],path,'retreat')
    except LiveControlError as exc:
        if not recoverable_hunt_failure(exc):
            raise
        log('Committed assault: withdrawal interrupted; reobserving before retry')
        return True
    awareness._guard(result,state.player.guid)
    _,actual=world_position(result)
    if actual.map_id!=where.map_id:
        raise LiveControlError('Map changed during tactical withdrawal')
    if not result.player.in_combat and actual.position.distance_to(path[-1])<=3:
        terrain.remember(actual)
        memory.offered.clear()
        routes.force_spawn_search=False
    return True


def advance_entrance(terrain,state,*,routes,world_position,navigate,nav,driver,log):
    """None = not applicable; True = handled movement; False = try the pull."""
    entries=getattr(driver,'active_quest_entries',())
    awareness=getattr(driver,'awareness',None)
    if (not isinstance(entries,tuple) or len(entries)!=1 or awareness is None or
            nav is None or state.player.in_combat):
        return None
    if terrain.entrance is not None and terrain.entrance.entry!=entries[0]:
        terrain.suspend_entrance()
    if routes.route_replans<2 and terrain.failures<2 and terrain.entrance is None and not any(key[1]==entries[0] for key in terrain.entrance_archive):
        return None
    _,where=world_position(state)
    origin=where.position
    rows=awareness.read(state,origin)
    living=[m for m in rows if m.health is not None and m.health>0]
    from wotlkbuddy.questing.loners import loners_only
    targets=loners_only(driver,state,where,[m for m in living if m.entry==entries[0]],living,lambda _:None)
    if not targets and any(m.entry==entries[0] for m in living):
        terrain.suspend_entrance()      # those here stand in a crowd; others stand apart
        return None
    # Terrain recovery is not permission to approach a rejected encounter.
    # Prefer a different live spawn of the same required entry, if one exists.
    if targets:
        safe=[m for m in targets if not recent_rejection(driver,where,m)]
        if not safe:
            if withdraw_entrance(terrain,state,where,routes=routes,world_position=world_position,
                    navigate=navigate,nav=nav,driver=driver,awareness=awareness,rows=rows,log=log):
                return True
            terrain.suspend_entrance()
            memo=getattr(driver,'rejected_encounters',{})
            blockers=tuple((mid,guid,pos) for (mid,guid),(pos,_) in memo.items()
                if mid==where.map_id and any(pos.distance_to(t.position)<=16 for t in targets))
            raise CapabilityBlockedEncounter(
                'Entrance model: required target still in rejected encounter memory; deferring until fresh reassessment',
                blockers=blockers)
        targets=safe
    memory=terrain.entrance
    if memory and (memory.map_id!=where.map_id or memory.entry!=entries[0]):
        terrain.suspend_entrance()
        memory=None
    nearby = nearby_selected_target(state, targets, where, memory) if not routes.force_spawn_search else None
    target=nearby or next((m for m in targets if memory and m.guid==memory.guid),None)
    if target is None and targets:
        target=min(targets,key=lambda m:m.position.distance_to(origin))
    if target is None:
        return None
    if floats_above(state,where,target.position):
        terrain.suspend_entrance()      # shot from the surface; there is no way in to find
        return None
    if origin.distance_to(target.position)>65:
        return None
    awareness._guard(state,state.player.guid)
    if memory is None or memory.guid!=target.guid or memory.target.distance_to(target.position)>5:
        terrain.suspend_entrance()
        memory=terrain.resume_entrance(where.map_id,target.entry,target.guid,target.position,origin)
        if memory is None:
            memory=EntranceMemory(where.map_id,target.entry,target.guid,target.position)
            terrain.entrance=memory
        else:
            log(f'Entrance model: resumed measured approach history ({len(memory.reached)} confirmed positions)')
        log(f'Entrance model: tracking required entry {target.entry} {target.guid} at '
            f'XYZ ({target.position.x:.2f},{target.position.y:.2f},{target.position.z:.2f})')
    else:
        if memory.target.distance_to(target.position)>2:
            memory.pending_path=()
        memory.target=target.position
    if not routes.force_spawn_search and valid_firing_offer(driver,state,where,target.position):
        return False
    if nearby is not None:
        memory.offered.append(origin)
        terrain.failures=0
        log('Entrance model: nearby verified quest target; assessing encounter before more navigation')
        return False
    if ready_position(nav,where,memory):
        if routes.force_spawn_search:
            routes.force_spawn_search=False
            terrain.failures=0
            return True
        t=state.combat_target
        if (state.player.target_guid==memory.guid and t and t.attackable and
                not t.dead and t.fireball_in_range is True):
            if local_firing_target(state,where,memory):
                offer_local_firing_position(state,where,memory,driver,awareness,world_position,routes,log)
            else:
                memory.offered.append(origin)
            terrain.failures=0
            log('Entrance model: reached new firing position on verified terrain; assessing encounter')
            return False
    return move_entrance(terrain,memory,state,where,routes=routes,world_position=world_position,
                         navigate=navigate,nav=nav,driver=driver,awareness=awareness,log=log)


def local_firing_target(state,where,memory):
    """Exact selected, hostile, live and in spell range; no proof of LOS."""
    t=getattr(state,'combat_target',None)
    return (t is not None and state.player.target_guid==memory.guid and
            t.entry_id==memory.entry and t.attackable and not t.dead and
            getattr(t,'reaction',None) in (1,2,3) and t.fireball_in_range is True and
            where.position.distance_to(memory.target)<=36 and
            not any(where.position.distance_to(p)<4 for p in memory.offered))


def select_for_firing(state,where,memory,awareness,log):
    """Target the objective itself once the mesh ends inside spell range.

    Live 20261218-045852: Captain Melrache stood 33 yards away and 4.6 yards
    up on a platform the mesh does not reach. The walk ended, nobody ever
    targeted him (the height check refused it), and 58 quest cycles went to
    'no further verified ramp/doorway route'. A mage shoots from here.
    """
    # The client's own range check decides, not a height rule: live
    # 20261218-171326 stood 35.1y away and 6.4y below him and never tried.
    gap=where.position.distance_to(memory.target)
    if state.player.in_combat or gap>40:
        log(f'Entrance model: mesh ends {gap:.1f}y from entry {memory.entry}; '
            + ('in combat' if state.player.in_combat else 'too far to try a spell'))
        return False
    current=awareness.acquire(state,memory.guid,memory.entry)
    ok=local_firing_target(current,where,memory)
    log(f'Entrance model: mesh ends {where.position.distance_to(memory.target):.1f}y from '
        f'entry {memory.entry}, {memory.target.z-where.z:+.1f}y up; '
        + ('selected it in spell range, pulling from here' if ok
           else 'could not select it in spell range from here'))
    return ok


def offer_local_firing_position(state,where,memory,driver,awareness,world_position,routes,log):
    """One bounded normal pull at a reachable-height target when staging stalls."""
    if routes.force_spawn_search or not local_firing_target(state,where,memory):
        return False
    memory.offered.append(where.position)
    driver.entrance_firing_offer=(where.map_id,memory.guid,where.position,memory.target)
    log('Entrance model: exact hostile within spell range; offering bounded pull from measured local ground')
    return True


def local_firing_step(nav,where,memory,hazards,check):
    """Try a short verified approach toward the target, not a blind W pulse."""
    start,target=where.position,memory.target
    if not 6<start.distance_to(target)<=40:
        return ()
    nearest=getattr(nav,'nearest_point',None)
    if not callable(nearest):
        return ()
    heading=atan2(target.y-start.y,target.x-start.x)
    for offset in (0.,pi/6,-pi/6,pi/3,-pi/3):
        check()
        desired=Vec3(start.x+4*cos(heading+offset),start.y+4*sin(heading+offset),start.z)
        try:
            point=nearest(where.map_id,desired)
            if (point is None or point.distance_to(desired)>2 or
                    point.distance_to(target)>start.distance_to(target)-1.5):
                continue
            path=verified_path(nav,where.map_id,start,point)
            if (path and 1.8<path_length(path)<=9 and
                    not route_reuses_collision(path,memory.avoidance_edges()) and
                    path_avoids_pack(path,hazards,radius=8.)):
                return path
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
    return ()


def valid_firing_offer(driver,state,where,target):
    """A one-shot entrance offer applies only to the current exact geometry."""
    offer=getattr(driver,'entrance_firing_offer',None)
    return (isinstance(offer,tuple) and len(offer)==4 and
            offer[0]==where.map_id and offer[1]==state.player.target_guid and
            offer[2].distance_to(where.position)<=1 and offer[3].distance_to(target)<=2 and
            where.position.distance_to(target)<=36 and
            state.combat_target is not None and state.combat_target.attackable and
            not state.combat_target.dead and getattr(state.combat_target,'reaction',None) in (1,2,3)
            and state.combat_target.fireball_in_range is True)


def turned_back(memory,actual,point,origin,log):
    """An encounter stopped the step. Where he stands unchanged, try another way next."""
    if actual.position.distance_to(origin)>=1.5:
        memory.turned_back=0
        log('Entrance model: encounter displaced player; retaining target and route goal')
        return
    memory.turned_back+=1
    memory.defer_threat_edge(actual.position,point)
    log('Entrance model: threat veto at unchanged position; seeking another approach to same target')


# Live 20261224-153339: a level 26 Footman stood in the way, and the same step was
# tried 18 times from the same spot, five times over: ten minutes standing still.
TURNED_BACK_LIMIT=3
# Steps in a row without new ground. It used to be steps in all: live 20261228-031238 he had
# climbed the tower of Northwatch Hold to 9 yards below Captain Fairmount, 66 yards to go,
# when the 18th step ended it.
IDLE_STEPS=18
NEW_GROUND_YARDS=3.


def move_entrance(terrain,memory,state,where,*,routes,world_position,navigate,nav,driver,awareness,log):
    if memory.turned_back>=TURNED_BACK_LIMIT:
        memory.steps=memory.turned_back=0
        memory.pending_path=()
        terrain.suspend_entrance(); put_off(memory.entry)
        raise EncounterRouteUnavailable('Entrance model: turned back three times from the same spot by enemies on '
                                        'the way; the other kills of this quest go first')
    if memory.steps>=IDLE_STEPS:
        put_off(memory.entry)
        # Start over next time rather than failing on sight: live
        # 20261217-220439 spent five minutes and fifty quest cycles raising
        # this at once, standing 40 yards from Captain Vachon.
        memory.steps=0
        memory.pending_path=()
        terrain.suspend_entrance()
        raise EncounterRouteUnavailable(f'Entrance model exhausted {IDLE_STEPS} movement attempts without reaching a viable firing position')
    def check():
        current=awareness.capture()
        awareness._guard(current,state.player.guid)
        if current.player.in_combat:
            raise LiveControlError('Aggro/combat detected during entrance planning')
    try:
        path=choose_route(nav,where,memory,check,
            failed_positions=terrain.failed_assault_positions(where.map_id,memory.entry,memory.target),log=log)
        check()
    except LiveControlError as exc:
        if 'Aggro/combat detected during entrance planning' in str(exc):
            return True
        raise
    memory.pending_path=path
    point=next_stage(path,memory.target)
    if point is None:
        if offer_local_firing_position(state,where,memory,driver,awareness,world_position,routes,log):
            terrain.failures=0
            return False
        path=local_firing_step(nav,where,memory,terrain.failed_assault_positions(
            where.map_id,memory.entry,memory.target),check)
        point=path[-1] if path else None
        if point is None:
            if select_for_firing(state,where,memory,awareness,log) and offer_local_firing_position(
                    awareness.capture(),where,memory,driver,awareness,world_position,routes,log):
                terrain.failures=0
                return False
            raise EncounterRouteUnavailable('Entrance model has no further verified ramp/doorway route; not circling the same target')
        memory.pending_path=path
        log('Entrance model: using short verified local firing approach instead of restarting the descent')
    origin=where.position
    prefix=path[:path.index(point)+1]
    if not path_avoids_pack(prefix,rejected_route_hazards(driver,where.map_id),radius=15.):
        memory.pending_path=()
        put_off(memory.entry)
        raise EncounterRouteUnavailable('Entrance model: proposed stage enters remembered unsafe encounter; '
                                        'deferring rather than forcing approach')
    memory.steps+=1
    memory.last_remaining=path_length(path)
    log(f'Entrance model step: {memory.last_remaining:.1f}y remaining along mesh; '
        f'next XYZ ({point.x:.2f},{point.y:.2f},{point.z:.2f}), climb {point.z-origin.z:+.1f}y')
    try:
        current=awareness.capture()
        awareness._guard(current,state.player.guid)
        if current.player.in_combat:
            return True
        _,measured=world_position(current)
        if measured.map_id!=where.map_id or measured.position.distance_to(origin)>1.5:
            memory.pending_path=()
            return True
        driver.entrance_approach_guid=memory.guid
        driver.entrance_guard_path=tuple(path)
        try:
            result=navigate(current,point,approach_path=prefix)
        finally:
            driver.entrance_approach_guid=None
            driver.entrance_guard_path=()
    except LiveControlError as exc:
        if not recoverable_hunt_failure(exc):
            raise
        current=awareness.capture()
        awareness._guard(current,state.player.guid)
        if current.player.in_combat:
            return True
        _,actual=world_position(current)
        if actual.map_id!=where.map_id:
            raise LiveControlError('Map changed during entrance approach')
        if unsafe_route_encounter(exc) or encounter_displaced_route(exc):
            memory.pending_path=()
            turned_back(memory,actual,point,origin,log)
            return True
        memory.reject(actual.position,point,origin)
        memory.pending_path=()
        log('Entrance model: recorded blocked corridor; will seek a different connected route: '+str(exc))
        return True
    _,actual=world_position(result)
    if actual.map_id!=where.map_id:
        raise LiveControlError('Map changed during entrance approach')
    if result.player.in_combat:
        return True
    # A small mesh/live height offset at a reached XY on a ramp is not
    # evidence that the corridor is blocked. Replan from actual XYZ instead.
    height_error=abs(actual.z-point.z)
    xy_error=((actual.x-point.x)**2+(actual.y-point.y)**2)**.5
    if actual.position.distance_to(point)>3 or (height_error>1.5 and
            (height_error>2.5 or xy_error>1.5 or point.z>=origin.z-.2 or actual.z>point.z)):
        memory.reject(actual.position,point,origin)
        memory.pending_path=()
        log(f'Entrance model: waypoint not reached on expected floor; '
            f'expected z={point.z:.2f}, measured z={actual.z:.2f}; corridor marked blocked')
    else:
        memory.pending_path=() if height_error>1.5 else (actual.position,*path[path.index(point)+1:])
        if height_error>1.5:
            log(f'Entrance model: reached ramp XY with {height_error:.1f}y mesh/live height offset; replanning from measured XYZ')
        memory.confirm(origin,actual.position)
        terrain.remember(actual)
        log(f'Entrance model: confirmed XYZ ({actual.x:.2f},{actual.y:.2f},{actual.z:.2f})')
    terrain.failures=0
    routes.force_spawn_search=False
    return True
