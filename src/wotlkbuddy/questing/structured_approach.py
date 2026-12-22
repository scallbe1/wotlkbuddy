"""Explore traversable approaches to required enemies in buildings or caves.

Walking range and spell range are distinct. Use complete mesh paths to
live targets (or sourced spawn positions) to find the entrance-facing
side, and consider isolated guards as intermediate objectives.
"""
from dataclasses import dataclass
from math import hypot

from wotlkbuddy.questing.hunt_routes import (
    path_avoids_pack, recoverable_hunt_failure, RouteCombatInterrupted)
from wotlkbuddy.questing.ranged_pull import firing_geometry_hint, short_path_clear
from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.combat import mob_roles
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


@dataclass(frozen=True)
class Approach:
    point: object
    target: object
    guid: str
    entry: int
    guard: bool
    length: float


def mesh_approaches(nav, world, target, *, hazards, visited, guard, require_firing=True):
    """Sample actual route bends; never invent a straight line through walls."""
    origin=world.position
    guard()
    try:
        raw=nav.find_path(world.map_id,origin,target)
        if not raw or raw[0].distance_to(origin)>3 or raw[-1].distance_to(target)>3:
            return []
        path=validate_nav_path(raw,origin,target,max_distance=160,max_step=5)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return []
    options=[]
    length=0.
    for index,(a,point) in enumerate(zip(path,path[1:]),1):
        guard()
        length+=a.distance_to(point)
        distance=point.distance_to(target)
        if require_firing:
            if not 18<=distance<=33 or abs(point.z-target.z)>4:
                continue
        elif not 20<=distance<=50 or length<8:
            continue
        if origin.distance_to(point)<4 or any(point.distance_to(p)<4 for p in visited):
            continue
        try:
            if require_firing and not firing_geometry_hint(nav,world.map_id,point,target):
                continue
            prefix=path[:index+1]
            if not path_avoids_pack(prefix,hazards,radius=19):
                continue
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
        options.append((length,point))
    return options


def linked_neighbors(target,center,enemies):
    """Same-entry enemies are separate individuals, not the same target."""
    return tuple(e for e in enemies if (target is None or e.guid!=target.guid)
                 and abs(e.position.z-center.z)<=6
                 and hypot(e.position.x-center.x,e.position.y-center.y)<=13)


def retreat_runway(nav,map_id,point,target,hazards):
    """An advisory seven-yard backstep runway on the current walkable floor."""
    dx,dy=point.x-target.x,point.y-target.y
    distance=hypot(dx,dy)
    if distance<1.:
        return False
    end=Vec3(point.x+7.2*dx/distance,point.y+7.2*dy/distance,point.z)
    try:
        return (path_avoids_pack((point,end),hazards,radius=19.)
                and short_path_clear(nav,map_id,(point,end)))
    except (OSError,ValueError,RuntimeError,TimeoutError,AttributeError):
        return False


def linked_firing_stages(nav,world,center,escorts,options,hazards,guard):
    """Prefer a common ranged opening and clear reverse lane for a controlled pair.

    Mesh evidence is not spell line-of-sight or control authorization. The
    ordinary live encounter assessment must still verify both exact targets,
    Polymorph readiness, resources and the confirmed aura.
    """
    if len(escorts)!=1 or not mob_roles.casts_at_range(escorts[0].entry):
        return []
    escort=escorts[0].position
    viable=[]
    for length,point in options:
        guard()
        if (not 20<=point.distance_to(center)<=32
                or not 20<=point.distance_to(escort)<=28
                or abs(point.z-escort.z)>4):
            continue
        if not retreat_runway(nav,world.map_id,point,center,hazards):
            continue
        guard()
        if firing_geometry_hint(nav,world.map_id,point,escort):
            viable.append((length,point))
    return viable


def plan_approach(nav, world, goal, enemies, unknown, *, visited, guard, player=None):
    """Prefer entrance-facing objective access; then isolated guard clearing."""
    target=min((e for e in enemies if e.entry==goal.entry),
               key=lambda e:e.position.distance_to(goal.position),default=None)
    center=target.position if target else goal.position
    hazards=[e.position for e in enemies]+[m.position for m in unknown]
    direct=mesh_approaches(nav,world,center,hazards=hazards,visited=visited,guard=guard)
    # A linked objective must not be pulled merely because geometry is clear.
    escorts=linked_neighbors(target,center,enemies)
    linked=bool(escorts)
    ranked=[]
    if not linked:
        ranked.extend(Approach(p,center,target.guid if target else '',goal.entry,False,d)
                      for d,p in direct)
    if ranked:
        return min(ranked,key=lambda a:a.length)
    # Clear outer guards first, not arbitrary mobs or a linked boss pack.
    guards=sorted((e for e in enemies if (target is None or e.guid!=target.guid) and
                   e.position.distance_to(center)<=55),
                  key=lambda e:e.position.distance_to(world.position))[:6]
    for enemy in guards:
        guard()
        # A guard standing with an ordinary partner is still a pull: the
        # partner is beatable, and the group discipline already fights two.
        # Requiring a completely clean thirteen yards made two guards outside a
        # house door veto each other forever -- live Arlan 20261217-025505 at
        # Nissa Agamand logged 94 routes rejected for hostile clearance while
        # the objective stood inside, unreachable on the ground mesh. Only a
        # partner this character cannot beat holds the guard out of reach.
        if player is not None and unwinnable_enemy(player,enemy):
            # Do not volunteer for the fight this character cannot finish.
            continue
        if any(other.guid!=enemy.guid and abs(other.position.z-enemy.position.z)<=6
               and hypot(other.position.x-enemy.position.x,other.position.y-enemy.position.y)<=13
               and (player is None or unwinnable_enemy(player,other))
               for other in enemies):
            continue
        if any(m.position.distance_to(enemy.position)<=16 for m in unknown):
            continue
        for length,point in mesh_approaches(nav,world,enemy.position,
                hazards=hazards,visited=visited,guard=guard):
            ranked.append(Approach(point,enemy.position,enemy.guid,enemy.entry,True,length))
    if ranked:
        return min(ranked,key=lambda a:a.length)
    # A caster-linked pair needs a common firing line and space to kite
    # before it is sensible to offer the boss firing stage.
    if target is not None and mob_roles.casts_at_range(target.entry) and len(escorts)==1:
        # For a selected healer, the live assessment controls the healer
        # while the partner is the damage focus. Reverse the geometry roles.
        pair_options=linked_firing_stages(nav,world,escorts[0].position,
            (target,),direct,hazards,guard)
    elif len(escorts)==1 and mob_roles.casts_at_range(escorts[0].entry):
        pair_options=linked_firing_stages(nav,world,center,escorts,direct,hazards,guard)
    else:
        pair_options=direct
    if pair_options:
        return min((Approach(p,center,target.guid if target else '',goal.entry,False,d)
                    for d,p in pair_options),key=lambda a:a.length)
    # A door or bend can hide every firing position. Explore a safe prefix
    # of the *actual* entrance route, not another radial guess.
    bends=mesh_approaches(nav,world,center,hazards=hazards,visited=visited,
                         guard=guard,require_firing=False)
    if bends:
        length,point=max(bends,key=lambda pair:pair[0])
        return Approach(point,center,target.guid if target else '',goal.entry,False,length)
    return None


def explore_required_approach(s, *, routes, goal, world, driver, nav, navigate,
                              capture, guard, world_position, clear_remaining_aggro,
                              drain_travel_corpses, log):
    """Attempt one verified entrance/guard approach using ordinary threat checks."""
    awareness=getattr(driver,'awareness',None)
    scanner=getattr(driver,'scan_hostiles',None)
    if awareness is None or not callable(scanner) or routes.route_replans<2:
        return False
    if routes.structured_attempts>=12:
        return False

    def check():
        current=capture()
        guard(current)
        if current.player.in_combat:
            raise RouteCombatInterrupted('Aggro/combat detected during structured approach planning')
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Structured approach interrupted by Escape or focus loss')

    state,enemies,unknown=awareness.survey(s,world,probe=False)
    if state.player.in_combat:
        clear_remaining_aggro(state)
        return True
    try:
        approach=plan_approach(nav,world,goal,enemies,unknown,player=(
            getattr(s,'player',None) or getattr(world,'player',None)),
                               visited=routes.staging_visited,guard=check)
    except RouteCombatInterrupted:
        current=capture()
        guard(current)
        if current.player.in_combat:
            clear_remaining_aggro(current)
        return True
    if approach is None:
        return False
    routes.structured_attempts+=1
    routes.staging_visited.append(approach.point)
    log(f'Structured approach {routes.structured_attempts}/12: '
        f'{"clear isolated entrance guard" if approach.guard else "explore entrance-facing mesh route"} '
        f'entry {approach.entry}; {approach.length:.1f}y via verified mesh route')
    try:
        state=capture()
        guard(state)
        if state.player.in_combat:
            clear_remaining_aggro(state)
            return True
        _,current=world_position(state)
        if current.map_id!=world.map_id or current.position.distance_to(world.position)>2:
            log('Structured approach: player moved during planning; refreshing route')
            return True
        s=navigate(state,approach.point)
        if s.player.in_combat:
            clear_remaining_aggro(s)
            return True
        _,where=world_position(s)
        if where.position.distance_to(approach.point)<=4 and approach.guard:
            # Scan the final short corridor without moving. The existing
            # exact-target, range, geometry, encounter and resource gates
            # still decide whether the guard can safely be pulled.
            s=scanner(s,where,[approach.target])
        if s.player.in_combat:
            s=clear_remaining_aggro(s)
        drain_travel_corpses(s)
    except LiveControlError as exc:
        if not recoverable_hunt_failure(exc):
            raise
        latest=capture()
        guard(latest)
        if latest.player.in_combat:
            clear_remaining_aggro(latest)
        log('Structured approach blocked; preserving this attempted position: '+str(exc))
    routes.force_spawn_search=False
    return True
