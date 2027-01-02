"""Destination-agnostic travel comparison using the verified home bind."""
from math import hypot, isfinite
from time import monotonic, sleep

from wotlkbuddy.questing.hearth import (
    HearthRideUnavailable, bind_matches_inn, ride_hearthstone,
    stone_slot, verified_innkeepers)
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.navigation.deep_water import SWIM_YARDS, swum
from wotlkbuddy.live.world_travel import validate_nav_path

RUN_YARDS_PER_SECOND=7.
FLIGHT_YARDS_PER_SECOND=28.
HEARTH_SECONDS=15.
# The same rule CopilotBuddy uses for a flight shortcut: take it when the
# whole trip beats walking by more than 30 seconds. (A 120-second rule kept
# him walking 2,400 yards to the Undercity when Hearthstone plus the
# Sepulcher bat saved 80 seconds, before counting fights on the way.)
MIN_SAVING_SECONDS=30.
# Live 20261226-031719: 31 cycles in a row, half an hour, each stopped at the same
# Voidwalker on the way out of Ambermill with the stone ready ('saves -334s').
STUCK_CYCLES=4


def bound_anchor(state,world,memory,spawns):
    hearth=getattr(state,'hearth',None)
    name=(getattr(hearth,'bind_name','') or '').strip().casefold()
    if not name:
        return None
    if (getattr(hearth,'bind_map_id',None) is not None
            and hearth.bind_map_id!=world.map_id):
        return None
    if (memory.get('anchor_name')==name and memory.get('anchor_map')==world.map_id
            and memory.get('anchor_position') is not None):
        return memory.get('anchor_entry'),memory['anchor_position']
    if spawns is None:
        return None
    entries=[entry for entry,_ in verified_innkeepers()
             if bind_matches_inn(hearth,entry)
             or (entry==memory.get('bind_entry') and name==memory.get('observed_bind_name'))]
    if len(entries)!=1:
        return None
    entry=entries[0]
    try:
        points=[s.position for s in spawns.find(entry,world.map_id,100)]
    except (AttributeError,TypeError,ValueError,OSError,RuntimeError):
        return None
    if not points or any(p.distance_to(points[0])>40. for p in points):
        return None
    point=points[0]
    memory.update(anchor_name=name,anchor_map=world.map_id,
                  anchor_position=point,anchor_entry=entry)
    return entry,point


DEATH_SECONDS=300.   # a walk through a camp he cannot beat costs a corpse run, at best
HIS_CAMP=50.         # yards: the one he stands in, and has just fought in


def route_danger(state,map_id):
    """path -> the yards he could have run in the time its fights would take.

    Live 20261223-172959: from the Undercity to Tarren Mill 'walk 550s' beat the
    flight to the Sepulcher by two minutes, past five Vile Fins and the
    Crushridge ogres. A route's length alone is not what it costs.

    Live 20270102-000545: eleven minutes after he had walked into a Grimtotem camp (162 s)
    the same way out again cost him a 'death' for that camp. He took the Hearthstone to the
    Crossroads, and had 1,600 yards back to the giver instead of 700.
    """
    level=getattr(getattr(state,'player',None),'level',None)
    race=getattr(getattr(state,'resources',None),'race_token','')
    if not isinstance(level,int) or not isinstance(race,str) or not race:
        return None
    from wotlkbuddy.navigation.crowd_model import Crowd,FIGHT_SECONDS
    from wotlkbuddy.navigation.route_planner import samples
    from wotlkbuddy.questing.planned_route import AT_THE_GOAL
    crowd=Crowd(map_id,level,race)
    def yards(path):
        points=[p for p,_ in samples(path)]
        fights=crowd.fights(points)
        lethal=any(crowd.unwinnable(s) and hypot(s[1]-path[-1].x,s[2]-path[-1].y)>AT_THE_GOAL
                   and hypot(s[1]-path[0].x,s[2]-path[0].y)>HIS_CAMP for s in fights)
        return RUN_YARDS_PER_SECOND*(FIGHT_SECONDS*len(fights)+(DEATH_SECONDS if lethal else 0.))
    return yards


LIFTS=4             # on one trip


def lift_on_the_way(raw,start,destination,map_id):
    from wotlkbuddy.questing.elevator_ride import elevator_source
    return elevator_source(raw,start,destination,map_id)


def walking_cost(nav,map_id,start,destination,danger=None,rides=0):
    """Yards of running to the destination, the lifts he rides on the way counted in; None without a way."""
    if start.distance_to(destination)<1.:
        return 0.
    try:
        raw=nav.find_path(map_id,start,destination)
        lift=lift_on_the_way(raw,start,destination,map_id) if raw and rides<LIFTS else None
        if lift is not None:
            # Live 20261227-040901: a city behind a lift had no way to it at all,
            # though he had ridden the Undercity's 21 times.
            before=raw[:lift.edge_index]
            after=walking_cost(nav,map_id,lift.destination,destination,danger,rides+1)
            return None if after is None else (sum(a.distance_to(b) for a,b in zip(before,before[1:]))
                +(danger(before) if danger and len(before)>1 else 0.)
                +RUN_YARDS_PER_SECOND*lift.elevator.period_ms/1000+after)
        if (not raw or raw[0].distance_to(start)>3
                or hypot(raw[-1].x-destination.x,raw[-1].y-destination.y)>3):
            return None
        path=validate_nav_path(raw,start,destination,max_step=18.)
        slow=swum(map_id,path)*(RUN_YARDS_PER_SECOND/SWIM_YARDS-1.)
        return sum(a.distance_to(b) for a,b in zip(path,path[1:]))+slow+(danger(path) if danger else 0.)
    except (LiveControlError,OSError,ValueError,RuntimeError,TimeoutError,AttributeError):
        return None


def quickest_seconds(nav,map_id,origin,destination,*,state=None,driver=None):
    """Seconds by the quickest known way from origin: walking, or a known flight."""
    walked=walking_cost(nav,map_id,origin,destination,route_danger(state,map_id))
    best=None if walked is None else walked/RUN_YARDS_PER_SECOND
    flown=flight_seconds(nav,map_id,origin,destination,state=state,driver=driver,walked=walked)
    if flown is not None and (best is None or flown<best):
        best=flown
    return best


def flight_seconds(nav,map_id,origin,destination,*,state,driver,walked=None):
    from wotlkbuddy.questing.flight_travel import BOARDING_SECONDS, FARE_RESERVE, flight_context
    context=flight_context(driver,map_id) if driver is not None else None
    if context is None or state is None:
        return None
    from wotlkbuddy.live.faction_catalog import character_team
    from wotlkbuddy.questing.transport_choices import travel_choices
    network,_,known,_,_=context
    team=character_team(state)
    cash=getattr(getattr(state,'resources',None),'money_copper',None)
    if team is None or cash is None:
        return None
    try:
        choices=travel_choices(nav,network,map_id=map_id,origin=origin,destination=destination,
                               known=known,team=team,cash=cash,reserve=FARE_RESERVE,
                               boarding_seconds=BOARDING_SECONDS,danger=route_danger(state,map_id),
                               direct=walked)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return None
    return min((c.seconds for c in choices if c.mode=='flight'),default=None)


def travel_saving(nav,map_id,origin,anchor,destination,*,state=None,driver=None):
    """Return estimated time saving, or None when no comparison is justified.

    After the Hearthstone a known flight may carry him on (live
    20261213-031527: from the spiders the walk to the Undercity is 2,275
    yards; from the Sepulcher inn it is 2,450, but the Sepulcher bat to the
    Undercity and a 483-yard walk takes about three minutes).
    """
    direct=quickest_seconds(nav,map_id,origin,destination,state=state,driver=driver)
    if direct is not None:
        from wotlkbuddy.questing.flight_travel import BOARDING_SECONDS
        gap=hypot(anchor.x-destination.x,anchor.y-destination.y)
        least=min(gap/RUN_YARDS_PER_SECOND,gap/FLIGHT_YARDS_PER_SECOND+BOARDING_SECONDS)
        if direct-least-HEARTH_SECONDS<=0.:
            return direct-least-HEARTH_SECONDS          # not even straight from the inn: no need to look
    onward=quickest_seconds(nav,map_id,anchor,destination,state=state,driver=driver)
    if onward is None:
        return None
    if direct is None:
        # Only use the shortcut if even the straight-line lower bound wins.
        direct=origin.distance_to(destination)/RUN_YARDS_PER_SECOND
    saving=direct-onward-HEARTH_SECONDS
    return saving if isfinite(saving) else None


def flight_instead(initial,world,destination,**kw):
    """No Hearthstone shortcut: a known flight path may still beat walking."""
    if not isinstance(getattr(kw.get('driver'),'flight_memo',None),dict):
        return initial,world
    from wotlkbuddy.questing.flight_travel import consider_flight
    return consider_flight(initial,world,destination,**kw)


def fastest_start(initial,world,destination,*,driver,log,**kw):
    """Portal, Hearthstone or flight when quicker than walking all the way."""
    from wotlkbuddy.questing.teleport import quicker
    state,where=quicker(initial,world,destination,driver=driver,log=log,**kw) or (initial,world)
    return quickest_way(state,where,destination,driver=driver,log=log,**kw)


def consider_hearth(initial,world,destination,*,driver,log,**kw):
    """The quickest way there; he stops where it lands him when a finished quest is handed in next door."""
    state,where=fastest_start(initial,world,destination,driver=driver,log=log,**kw)
    if where.position.distance_to(world.position)>RIDE_YARDS:
        from wotlkbuddy.questing.hunt_telemetry import HandInHere
        from wotlkbuddy.questing.quest_batching import NEXT_DOOR_YARDS
        # Live 20261229-221338: by teleport to Orgrimmar on his way to Ashenvale, and past a hand-in 380 yards off.
        beside=max(NEXT_DOOR_YARDS,where.position.distance_to(destination)/4 if destination else 0.)
        for quest_id,(title,place) in getattr(driver,'ready_receivers',{}).items():
            if place.distance_to(where.position)<=beside:
                raise HandInHere(state.player.guid,quest_id,f'{title!r} is handed in '
                                 f'{place.distance_to(where.position):.0f}y from here; doing that before going on')
        repair=getattr(driver,'repair_in_town',None)
        if callable(repair) and repair() is not None:
            state=kw['capture']()
            where=kw['world_position'](state)[1]
    return state,where


RIDE_YARDS=200.


def tried_before(memory,destination):
    """He set out for this place in an earlier one of the cycles that ended at once; notes it.

    Live 20261229-221338: no way to one chest, four times; then the next quest, 315 yards off
    with a free way to it, began with the Hearthstone and a flight to another zone.
    """
    cycle=memory.get('stuck_cycles',0)
    if not cycle:
        memory.pop('stuck_goals',None)
    goals=memory.setdefault('stuck_goals',[])
    first=min((c for g,c in goals if g.distance_to(destination)<=60. and c<=cycle),default=None)
    if first is None:
        goals.append((destination,cycle))
    return first is not None and first<cycle


def quickest_way(initial,world,destination,*,spawns=None,capture,driver,nav,
                    world_position,pid,log,now=monotonic,sleep=sleep):
    """Compare routes before any strategic movement; return fresh origin."""
    from wotlkbuddy.questing.flight_travel import travel_note
    memory=getattr(driver,'hearth_memory',None)
    hearth=getattr(initial,'hearth',None)
    cooldown=getattr(hearth,'cooldown_remaining',None)
    if cooldown:
        travel_note(driver,log,f'Hearthstone: not ready ({cooldown/60:.0f} min cooldown left)')
    if (not isinstance(memory,dict) or hearth is None or initial.truncated
            or initial.player.dead or initial.player.in_combat
            or hearth.cooldown_remaining!=0 or stone_slot(initial) is None
            or now()-memory.get('last_ride',-1e9)<60.):
        return flight_instead(initial,world,destination,capture=capture,driver=driver,
            nav=nav,world_position=world_position,pid=pid,log=log)
    if driver.emergency_stop_requested() or not driver.wow_is_foreground():
        raise LiveControlError('Escape or focus loss before strategic travel')
    # A short direct distance alone is not proof of a short route.
    resolved=bound_anchor(initial,world,memory,spawns)
    if resolved is None:
        return flight_instead(initial,world,destination,capture=capture,driver=driver,
            nav=nav,world_position=world_position,pid=pid,log=log)
    entry,anchor=resolved
    saving=travel_saving(nav,world.map_id,world.position,anchor,destination,state=initial,driver=driver)
    stuck=(tried_before(memory,destination) and memory.get('stuck_cycles',0)>=STUCK_CYCLES
           and anchor.distance_to(world.position)>RIDE_YARDS)
    if not stuck and (saving is None or saving<=MIN_SAVING_SECONDS):
        travel_note(driver,log,'Hearthstone: not used ('+('no comparable route from the inn' if saving is None
                    else f'saves {saving:.0f}s, needs over {MIN_SAVING_SECONDS:.0f}s')+')')
        return flight_instead(initial,world,destination,capture=capture,driver=driver,
            nav=nav,world_position=world_position,pid=pid,log=log)
    current=capture()
    actual,where=world_position(current)
    if (actual!=pid or where.map_id!=world.map_id or current.truncated
            or current.player.guid!=initial.player.guid or current.player.dead
            or current.player.in_combat):
        raise LiveControlError('Player state changed during strategic travel planning')
    if where.position.distance_to(world.position)>2.:
        return current,where
    why='he was getting nowhere here' if stuck else f'{saving:.0f} seconds quicker than walking'
    current_name=(getattr(current.hearth,'bind_name','') or '').strip().casefold()
    if current_name!=memory.get('anchor_name'):
        return current,where
    memory.update(bind_entry=entry,bind_map=world.map_id)
    log(f'Strategic travel: Hearthstone via {current_name} '+(f'after {memory.pop("stuck_cycles")} cycles stopped here'
        if stuck else f'saves estimated {saving:.0f}s')+'; original destination retained')
    try:
        state=ride_hearthstone(dest=anchor,memory=memory,capture=capture,
            driver=driver,world_position=world_position,log=log,now=now,
            sleep=sleep,blocked_route=True,planned_bind=current_name,why=why)
    except HearthRideUnavailable as exc:
        log(f'Strategic travel: Hearthstone skipped: {exc}')
        state=capture()
    actual,where=world_position(state)
    if (actual!=pid or where.map_id!=world.map_id or state.truncated
            or state.player.guid!=initial.player.guid or state.player.dead
            or state.player.in_combat):
        raise LiveControlError('Unsafe or changed player state after Hearthstone check')
    # From the inn a known flight may be the rest of the way.
    return flight_instead(state,where,destination,capture=capture,driver=driver,
        nav=nav,world_position=world_position,pid=pid,log=log)
