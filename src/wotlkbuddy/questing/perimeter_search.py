"""Bounded target-relative perimeter search; no building or quest coordinates.

Mesh connectivity is a walking constraint, not proof of spell visibility.
The existing combat engine verifies damage and clears threats along the way.
"""
from dataclasses import dataclass, field
from math import atan2, cos, hypot, pi, sin
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.ranged_pull import short_path_clear
from wotlkbuddy.questing.geometry_firing_route import local_collision_route, static_visibility_hint
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.navigation.realm_mesh import firing_perch_risky

MAX_PERIMETER_STEPS = 12


@dataclass
class PerimeterSearch:
    direction: int = 1
    visited: list = field(default_factory=list)
    blocked: list = field(default_factory=list)
    target: Vec3 | None = None
    exhausted_origin: Vec3 | None = None
    static_attempt_origin: Vec3 | None = None
    static_attempt_target: Vec3 | None = None
    doorway_from: object = None     # where he stood when he last looked for the way in

    def route(self, nav, map_id, origin, target, *, check):
        if self.exhausted_origin is not None and origin.distance_to(self.exhausted_origin)<2.:
            return None
        radius=hypot(origin.x-target.x,origin.y-target.y)
        if not 3.5<=radius<=42:
            return None
        bearing=atan2(origin.y-target.y,origin.x-target.x)
        # Stay close to the structure, taking consecutive angular steps.
        # A modest outward move is allowed when a wall blocks the inner ring.
        for side in (self.direction,-self.direction):
            for angle in (pi/6,pi/4):
                for ring in (max(6.,radius-2.),max(6.,radius),min(34.,radius+2.)):
                    check()
                    a=bearing+side*angle
                    desired=Vec3(target.x+ring*cos(a),target.y+ring*sin(a),origin.z)
                    try:
                        point=nav.nearest_point(map_id,desired)
                        if (point is None or point.distance_to(desired)>3.
                                or not 4.5<=hypot(point.x-target.x,point.y-target.y)<=36.
                                or origin.distance_to(point)<3.
                                or firing_perch_risky(map_id,point)
                                or any(point.distance_to(p)<3. for p in (*self.visited,*self.blocked))):
                            continue
                        raw=nav.find_path(map_id,origin,point)
                        if not raw or raw[0].distance_to(origin)>2 or raw[-1].distance_to(point)>2:
                            continue
                        path=validate_nav_path(raw,origin,point,max_distance=32,max_step=5)
                        if not path or not short_path_clear(nav,map_id,path):
                            continue
                        # Reject shortcuts through the center or a different floor.
                        if any(hypot(p.x-target.x,p.y-target.y)<4.5 for p in path):
                            continue
                    except (OSError,ValueError,RuntimeError,TimeoutError,TypeError,AttributeError):
                        continue
                    check()
                    self.direction=side
                    self.exhausted_origin=None
                    return path
        self.exhausted_origin=origin
        return None


DOORWAY_RANGE = 28.   # cast from no farther than this
DOORWAY_STEP = 2.     # yards between points tried along the walk in


def walk_points(path, step=DOORWAY_STEP):
    """The path's points, with extra ones every `step` yards along each leg."""
    out = [path[0]]
    for a, b in zip(path, path[1:]):
        n = max(1, int(a.distance_to(b) // step))
        out += [Vec3(a.x+(b.x-a.x)*i/n, a.y+(b.y-a.y)*i/n, a.z+(b.z-a.z)*i/n) for i in range(1, n+1)]
    return out


def open_line(nav, map_id, spot, goal):
    """A spell from here gets there: the realm's walls say so, or the ground runs straight and unbroken."""
    from wotlkbuddy.questing.sight import no_shot, sight
    return not no_shot(map_id, spot, goal) and (sight(map_id, spot, goal) is True or short_path_clear(nav, map_id, [spot, goal]))


def doorway_route(nav, map_id, origin, target, *, avoid=()):
    """The walk in toward a target behind walls, up to the first spot that sees it.

    Live 20261220-040351: Ivar the Foul stood inside his house. Every cast
    failed 'Target not in line of sight' and the perimeter search took him
    round the outside, closer each time, until he had circled the house at
    seven yards from Ivar, the wall still between them. The walking route to
    a creature indoors goes through the door; the first point on it from which
    the ground runs straight and unbroken to the target (the native mesh is cut
    by walls) is a spot with no wall in between. Returns the path to that spot.
    """
    try:
        goal = nav.nearest_point(map_id, target)
        if goal is None or goal.distance_to(target) > 3.:
            return None
        if short_path_clear(nav, map_id, [origin, goal]):
            return None    # the ground already runs straight to it: not a wall
        raw = nav.find_path(map_id, origin, goal)
        path = validate_nav_path(raw, origin, goal, max_distance=90, max_step=5) if raw else None
        if not path:
            return None
        walked = walk_points(path)
        for i, point in enumerate(walked):
            if (point.distance_to(origin) < 3. or point.distance_to(goal) > DOORWAY_RANGE
                    or any(point.distance_to(p) < 3. for p in avoid)):
                continue
            if open_line(nav, map_id, point, goal):
                return walked[:i+1] if i else None
    except (OSError, ValueError, RuntimeError, TimeoutError, TypeError, AttributeError, LiveControlError):
        return None
    return None


def choose_perimeter_route(search,nav,where,target,*,check,log):
    """Try known static wall access before the older radial sector search."""
    unchanged=(search.static_attempt_origin is not None
               and search.static_attempt_target is not None
               and search.static_attempt_origin.distance_to(where.position)<2.
               and search.static_attempt_target.distance_to(target)<2.)
    if not unchanged:
        next_check=0.
        interrupted=None
        def cancelled():
            nonlocal next_check,interrupted
            if interrupted is not None:
                return True
            if monotonic()>=next_check:
                try:
                    check()
                except LiveControlError as exc:
                    interrupted=exc
                    return True
                next_check=monotonic()+.5
            return False
        status,path=local_collision_route(nav,where.map_id,where.position,target,
                                          cancelled=cancelled)
        if interrupted is not None:
            raise interrupted
        if status not in ('unknown','already_clear'):
            check()
        if status not in ('unknown','already_clear'):
            search.static_attempt_origin=where.position
            search.static_attempt_target=target
            log(f'Static VMAP firing access: {status}')
        if path and not any(path[-1].distance_to(p)<3.
                            for p in (*search.visited,*search.blocked)):
            log('Static VMAP wall detected; verified a native route to visible firing access')
            return path,True
    return search.route(nav,where.map_id,where.position,target,check=check),False


def refresh_perimeter_plan(capture,guard,world_position,target_xyz,where,target,guid,entry,path):
    """Do not execute a static route after the target or player has moved."""
    current=capture()
    guard(current)
    _,actual=world_position(current)
    if (current.player.in_combat or current.player.target_guid!=guid
            or not current.combat_target or current.combat_target.dead
            or current.combat_target.entry_id!=entry or actual.map_id!=where.map_id
            or actual.position.distance_to(where.position)>.75):
        return current,False
    new_target=target_xyz(current)
    return current,(new_target.distance_to(target)<=2.
        and 7.<=path[-1].distance_to(new_target)<=30.
        and static_visibility_hint(actual.map_id,path[-1],new_target) is True)


def perimeter_reposition(state,guid,entry,attempt,*,driver,nav,navigate,
                         world_position,target_xyz,capture,guard,searches,log):
    if state.player.in_combat:
        return state,False
    if (state.player.target_guid!=guid or not state.combat_target
            or state.combat_target.entry_id!=entry or state.combat_target.dead):
        raise LiveControlError('Target changed before LOS recovery')
    guard(state)
    _,where=world_position(state)
    target=target_xyz(state)
    key=(where.map_id,guid)
    search=searches.get(key)
    if search is None or search.target is None or search.target.distance_to(target)>6.:
        search=searches[key]=PerimeterSearch(target=target)
    while len(searches)>32:
        searches.pop(next(iter(searches)))
    if not search.visited:
        search.visited.append(where.position)
    def check():
        observed=capture()
        guard(observed)
        if observed.player.in_combat:
            raise LiveControlError('Combat began during perimeter planning')
    path,static_route,doorway=None,False,False
    if search.doorway_from is None or search.doorway_from.distance_to(where.position)>5.:
        search.doorway_from=where.position      # again after a fight on the way: from there it is another walk
        path=doorway_route(nav,where.map_id,where.position,target,avoid=(*search.visited[1:],*search.blocked))
        doorway=path is not None
    if not path:
        path,static_route=choose_perimeter_route(search,nav,where,target,check=check,log=log)
    if not path:
        if attempt==0 or not search.exhausted_origin:
            log('Perimeter search: no new connected sector; retaining measured approach evidence')
        return state,False
    if static_route:
        state,valid=refresh_perimeter_plan(capture,guard,world_position,target_xyz,
                                           where,target,guid,entry,path)
        if not valid:
            log('Static firing access changed during planning; refreshing live objective')
            return state,False
    point=path[-1]
    direction='counterclockwise' if search.direction>0 else 'clockwise'
    mode=('Walking in along the route toward it, to the first spot with no wall between'
          if doorway else 'Static collision approach' if static_route
          else f'Perimeter search {attempt+1}/{MAX_PERIMETER_STEPS}: {direction}')
    log(f'{mode}; '
        f'target {guid}; next XYZ ({point.x:.2f},{point.y:.2f},{point.z:.2f}); '
        f'current range {where.position.distance_to(target):.1f}y; clearing corridor guards')
    from wotlkbuddy.questing.hunt_routes import recoverable_hunt_failure
    from wotlkbuddy.questing.threat_scan import FIRING_STEP_YARDS
    named=getattr(driver,'named_objective',None)
    way=(where.position,*path)
    if (isinstance(named,tuple) and len(named)==2 and named[0]==entry
            and sum(a.distance_to(b) for a,b in zip(way,way[1:]))<=FIRING_STEP_YARDS):
        # Stepping a few yards for line of sight on the named creature: its
        # own guards are the fight he came for, not a reason to stand still.
        # On a longer way in they are pulled one by one (live 20270101-190757,
        # Tinkerer Sniggles: 29 yards past three of them, and four killed him).
        driver.firing_step_objective=(guid,target)
    try:
        result=(navigate(state,point,approach_path=path,preserve_approach=True)
                if static_route else navigate(state,point,approach_path=path))
    except LiveControlError as exc:
        if not recoverable_hunt_failure(exc):
            raise
        search.blocked.append(point)
        result=capture()
        guard(result)
        log('Perimeter sector interrupted: '+str(exc))
    finally:
        driver.firing_step_objective=None
    guard(result)
    if result.player.in_combat:
        return result,False
    _,actual=world_position(result)
    if actual.map_id!=where.map_id:
        raise LiveControlError('Map changed during perimeter search')
    reached=actual.position.distance_to(point)<= (1.5 if static_route else 2.)
    if reached:
        search.visited.append(actual.position)
        del search.visited[:-32]
        log(f'Perimeter sector confirmed: XYZ ({actual.x:.2f},{actual.y:.2f},{actual.z:.2f}); '
            f'range {actual.position.distance_to(target):.1f}y; LOS still requires spell evidence')
    else:
        search.blocked.append(point)
    # Proactive guard clearing may legitimately change the selected target.
    # Reacquire the required GUID; no damage authorization by name alone.
    awareness=getattr(driver,'awareness',None)
    if result.player.target_guid!=guid and awareness is not None:
        result=awareness.acquire(result,guid,entry)
        guard(result)
    t=result.combat_target
    if result.player.in_combat:
        return result,False
    if result.player.target_guid!=guid or not t or t.entry_id!=entry:
        from wotlkbuddy.questing.hunt_attack import TargetReassessment
        raise TargetReassessment('Perimeter guard clearing changed target; refreshing live objective')
    del search.blocked[:-32]
    if t.dead:
        return result,True
    if static_route and reached:
        reached=static_visibility_hint(actual.map_id,actual.position,target_xyz(result)) is True
    return result,reached and t.fireball_in_range is True


def into_view(state,entry,world_position,target_xyz,settle,log,reposition):
    """Before the first cast at a target behind a wall: to where he can see it.

    Live 20270101-191358: Tinkerer Sniggles stands in a building. Two Fireballs went into its wall from
    outside before he looked for the door, though the realm's walls were known all along. From the new
    place the fight is judged afresh: who stands near it there is not who stood near it outside.
    """
    from wotlkbuddy.questing.hunt_attack import TargetReassessment
    from wotlkbuddy.questing.sight import no_shot
    guid,moved=state.player.target_guid,False
    for attempt in range(MAX_PERIMETER_STEPS):
        where=world_position(state)[1]
        if state.player.in_combat or not no_shot(where.map_id,where.position,target_xyz(state)):
            break
        if not attempt:
            log('A wall stands between him and the target; walking in to where he can see it')
        state,went=reposition(state,guid,entry,attempt)
        if state.player.in_combat:
            settle(state)
            raise TargetReassessment('fought on the way in')
        moved=moved or went
        if not went:
            break
    if moved:
        raise TargetReassessment('in view now; judging the fight from here')
    return state
