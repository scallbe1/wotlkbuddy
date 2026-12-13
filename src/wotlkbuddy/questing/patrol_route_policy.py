"""Choose mesh contour routes before declaring a patrol corridor blocked."""
from wotlkbuddy.questing.elite_avoidance import (
    static_patrols, remembered_patrols, route_patrols,
    observe_dangerous_patrols, patrol_path_clear)
from wotlkbuddy.questing.elite_evacuation import clearance, threatened
from wotlkbuddy.questing.patrol_contours import contour_route
from wotlkbuddy.questing.hunt_routes import detour_around_encounters
from wotlkbuddy.live.control import LiveControlError


def patrol_aware_bypass(nav,world,dest,driver,capture,guard,log,*,max_distance):
    """Plan round the elites first; then a strictly clear route, then a short live-watched contour."""
    map_id=world.map_id
    origin=world.position
    if getattr(driver,'hunt_travel_kind',None)!='elite_evacuation':
        from wotlkbuddy.questing.planned_route import plan_patrol_route
        planned=plan_patrol_route(nav,world,dest,driver,capture,guard,log,max_distance=max_distance)
        if planned:
            return planned
    from wotlkbuddy.questing.elite_threats import near_path
    static=near_path(static_patrols(driver,map_id),(origin,dest),reach=200.)
    live=remembered_patrols(driver,map_id)
    if getattr(driver,'hunt_travel_kind',None)=='elite_evacuation':
        static=()
    hazards=route_patrols(driver,map_id)
    wide=getattr(driver,'patrol_observe',None)
    checks=0
    def check():
        nonlocal checks
        checks+=1
        current=capture()
        guard(current)
        if current.player.in_combat:
            raise LiveControlError('Unsafe encounter: combat began during patrol detour')
        if static and callable(wide) and checks%20==1 and clearance(origin,static)<150:
            if observe_dangerous_patrols(driver,current,world,wide(current,origin)) or threatened(driver,world):
                raise LiveControlError('Unsafe encounter: live elite near contour planning; evacuate')
    if static:
        log(f'Patrol contour planning: static clearance start {clearance(origin,static):.1f}y, '
            f'destination {clearance(dest,static):.1f}y; {len(live)} live threat positions')
    # clearance() is yards outside each elite's own range (elite_threats).
    patrol_local=bool(static and clearance(origin,static)<=origin.distance_to(dest)+80)
    if patrol_local and clearance(dest,static)>=0:
        path=contour_route(nav,map_id,origin,dest,static,live,guard=check,log=log,
                           max_distance=max_distance)
        if path and patrol_path_clear(path,hazards):
            return path
    # A destination inside the static sweep cannot satisfy even a perfect
    # strict route. Do not keep retrying dozens of impossible radial paths.
    if not static or clearance(dest,static)>=0:
        path=detour_around_encounters(nav,map_id,origin,dest,(),
                patrol_hazards=hazards,guard=check,log=log,max_distance=max_distance)
        if path:
            return path
    if not patrol_local:
        if not static:
            return None
        log('Local terrain obstruction, not nearby elite patrol; trying bounded contour once')
        return contour_route(nav,map_id,origin,dest,static,live,guard=check,log=log,
                             query_limit=160,max_distance=max_distance)
    if not callable(wide) or origin.distance_to(dest)>150:
        return None
    state=capture()
    guard(state)
    if state.player.in_combat or observe_dangerous_patrols(
            driver,state,world,wide(state,origin)) or threatened(driver,world):
        raise LiveControlError('Unsafe encounter: live elite near contour approach; evacuate')
    path=contour_route(nav,map_id,origin,dest,static,live,
                       guard=check,log=log,strict=False,max_distance=max_distance)
    if path and patrol_path_clear(path,live):
        log('Patrol contour selected: live census clear; short checked movement only')
        return path
    return None


def requires_patrol_watch(driver,world,legs):
    """Only the selected mesh route may take a watched static-envelope crossing."""
    if getattr(driver,'hunt_travel_kind',None)=='elite_evacuation':
        return False
    from wotlkbuddy.questing.planned_route import active_plan
    if active_plan(driver,world.map_id,world.position) is not None:
        return False    # the plan already times the crossing against the patrol
    static=static_patrols(driver,world.map_id)
    return bool(static and not patrol_path_clear(legs,static))


def verify_watched_departure(driver,state,world):
    wide=getattr(driver,'patrol_observe',None)
    if not callable(wide):
        raise LiveControlError('Unsafe encounter: patrol watch census unavailable')
    if observe_dangerous_patrols(driver,state,world,wide(state,world.position)) or threatened(driver,world):
        raise LiveControlError('Unsafe encounter: live elite at contour departure; evacuate')

