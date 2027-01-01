"""Intercept a moving NPC on its recorded patrol instead of following it.

Route timing is estimated from same-GUID motion, not assumed waypoint speeds.
If outrunning the patrol is impossible, wait on the actual route for its return.
"""
from math import inf

from wotlkbuddy.live import standstill
from wotlkbuddy.questing.npc_patrol import (
    nearby_npc, PatrolSighting, INTERACTION_YARDS, PRESELECT_YARDS,
    open_patrol_window, patrol_sweep_budget, walk_patrol_leg,
)


def projection(a,b,p):
    dx,dy,dz=b.x-a.x,b.y-a.y,b.z-a.z
    length=a.distance_to(b)
    if length<.1:
        return a,0.,length
    t=max(0.,min(1.,((p.x-a.x)*dx+(p.y-a.y)*dy+(p.z-a.z)*dz)/length**2))
    return type(a)(a.x+t*dx,a.y+t*dy,a.z+t*dz),t,length


def intercept_point(points,origin,previous,current,elapsed,route_length):
    """Find an actual forward waypoint with a feasible player ETA."""
    speed=previous.distance_to(current)/elapsed if .1<=elapsed<=5 else 0.
    if not .4<=speed<=8:
        return None
    motion=(current.x-previous.x,current.y-previous.y,current.z-previous.z)
    moved=previous.distance_to(current)
    segments=[]
    for i,a in enumerate(points):
        b=points[(i+1)%len(points)]
        projected,t,length=projection(a,b,current)
        if length<.1 or projected.distance_to(current)>10:
            continue
        dot=sum(x*y for x,y in zip(motion,(b.x-a.x,b.y-a.y,b.z-a.z)))/(length*moved)
        if dot>.65:
            segments.append((projected.distance_to(current)+(1-dot)*5,i,t,length))
    if not segments:
        return None
    _,i,t,length=min(segments)
    ahead=length*(1-t)
    for offset in range(min(len(points),12)):
        j=(i+offset+1)%len(points)
        goal=points[j]
        if ahead>250:
            break
        # Account for preflight and steering; require arrival before NPC.
        direct=origin.distance_to(goal)
        if ahead/speed>=direct/4.5+3:
            distance=route_length(origin,goal) if route_length else direct
            if distance is not None and ahead/speed>=distance/4.5+3:
                return goal
        ahead+=goal.distance_to(points[(j+1)%len(points)])
    return None


def wait_point(points,origin,route_length):
    """Choose a nearby reachable patrol waypoint, not the spawn anchor."""
    ranked=sorted(points,key=origin.distance_to)[:5]
    best=None
    best_length=inf
    for point in ranked:
        distance=route_length(origin,point) if route_length else origin.distance_to(point)
        if distance is not None and distance<best_length:
            best,best_length=point,distance
    return best


def select_for_interaction(state,mob,npc_name,npc_id,owner,capture,driver,sleep,now,log):
    from wotlkbuddy.questing.npc_visit import target_npc, NpcTargetUnavailable
    if state.player.target_guid.lower()==mob.guid.lower():
        return state
    try:
        selected=target_npc(npc_name,npc_id,owner,capture,driver,sleep,now,log,timeout=1.2)
    except NpcTargetUnavailable:
        return None
    return selected if selected.player.target_guid.lower()==mob.guid.lower() else None


WALK_YARDS = 2.5        # a second
WAIT_STATUS_SECONDS = 30.
WAIT_STALL_SECONDS = 120.
STANDS_SECONDS = 1.5    # on one spot this long, he has stopped there


def wait_for_window(*,observe,capture,driver,npc_name,npc_id,owner,sleep,now,deadline,log,open_window,
                    stall_seconds=WAIT_STALL_SECONDS,walk_up=None):
    # No travel, no repeated route initialization, no chat if already selected.
    # The sweep budget is a whole loop -- 930 s for Hamlin Atkins' 66-point
    # route -- and a stationary wait used to spend all of it in silence while
    # the merchant was visible and targeted 20 y away (live 20261217-104158:
    # 1m54 to 17m24 standing on his route, sixty 'Targeting' lines, no sale).
    # Track the gap instead: say what it is, and stop as soon as it stops
    # closing so the caller can try another merchant.
    started=now()
    closest=inf
    closest_at=started
    reported=0.
    stands=since=tried=None      # where he was last seen, since when; where walking up to him failed
    for _ in range(6000):
        if now()>=deadline:
            break
        state,where=observe()
        mob=nearby_npc(state,where,driver,npc_id)
        if mob is not None:
            distance=mob.position.distance_to(where.position)
            if distance < closest - 0.5:
                closest, closest_at = distance, now()
            if stands is None or stands.distance_to(mob.position) > .3:
                stands, since = mob.position, now()
            if (walk_up is not None and INTERACTION_YARDS < distance <= PRESELECT_YARDS
                    and now()-since >= STANDS_SECONDS and stands != tried):
                # Live 20270101-194754: Lizzarik had stopped four yards off and he waited two minutes for him
                # to come the last step.
                log(f'{npc_name} has stopped {distance:.0f} y away; walking up to him')
                tried=stands
                walk_up(stands)
                continue
        if mob is not None and INTERACTION_YARDS < distance <= PRESELECT_YARDS:
            waited=now()-started
            if waited-reported >= WAIT_STATUS_SECONDS:
                reported=waited
                log(f'Waiting here for {npc_name}: he is {distance:.0f} y away '
                    f'(closest so far {closest:.0f} y, {waited:.0f} s waited)')
            if now()-closest_at >= stall_seconds:
                log(f'{npc_name} stopped closing: closest pass was {closest:.0f} y away '
                    f'after {now()-started:.0f} s of waiting')
                return None
        if mob is not None and mob.position.distance_to(where.position)<=PRESELECT_YARDS:
            selected=select_for_interaction(state,mob,npc_name,npc_id,owner,capture,driver,sleep,now,log)
            if selected is not None:
                if selected is not state:
                    state,where=observe()
                    mob=nearby_npc(state,where,driver,npc_id)
                if (mob is not None and state.player.target_guid.lower()==mob.guid.lower()
                        and mob.position.distance_to(where.position)<=(INTERACTION_YARDS if open_window else 4.5)):
                    if not open_window:
                        return state
                    opened=open_patrol_window(state,observe=observe,driver=driver,npc_name=npc_name,
                        target_guid=mob.guid,sleep=sleep,now=now,log=log)
                    if opened is not None:
                        return opened
        sleep(.05)
    return None


def intercept_patrol(*,points,npc_name,npc_id,owner,observe,capture,driver,sleep,now,log,
                     walk,route_length,open_window):
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable
    state,where=observe()
    mob=nearby_npc(state,where,driver,npc_id)
    goal=None
    if mob is not None:
        if mob.position.distance_to(where.position)<=INTERACTION_YARDS:
            opened=wait_for_window(observe=observe,capture=capture,driver=driver,npc_name=npc_name,
                npc_id=npc_id,owner=owner,sleep=sleep,now=now,deadline=now()+2.,log=log,open_window=open_window)
            if opened is not None:
                return opened
        first=mob.position
        stamp=now()
        sleep(.4)
        state,where=observe()
        second=nearby_npc(state,where,driver,npc_id)
        if second is not None and second.guid==mob.guid:
            goal=intercept_point(points,where.position,first,second.position,now()-stamp,route_length)
    if goal is None:
        goal=wait_point(points,where.position,route_length)
    if goal is None:
        raise NpcTargetUnavailable(f'{npc_name}: no reachable patrol intercept')
    log(f'{npc_name} walks a patrol route; heading to a spot on his route instead of chasing him')
    approach=now()+min(900.,max(120.,120.+where.position.distance_to(goal)))
    for _ in range(3):
        try:
            if where.position.distance_to(goal)>1.8:
                walk_patrol_leg(goal,walk=walk,observe=observe,deadline=approach,
                                now=now,log=log,npc_name=npc_name)
        except PatrolSighting:
            # A close pass can interrupt the route; do not chase a new point.
            opened=wait_for_window(observe=observe,capture=capture,driver=driver,npc_name=npc_name,
                npc_id=npc_id,owner=owner,sleep=sleep,now=now,deadline=now()+3.,log=log,open_window=open_window)
            if opened is not None:
                return opened
            _,where=observe()
            continue
        break
    def walk_up(point):
        try:
            walk_patrol_leg(point,walk=walk,observe=observe,deadline=now()+60.,now=now,log=log,npc_name=npc_name)
        except PatrolSighting:
            pass        # near enough to talk to him
        except EncounterRouteUnavailable as exc:
            log(f'{npc_name}: no way to where he stands: {exc}')
    round_yards=sum(a.distance_to(b) for a,b in zip(points,(*points[1:],points[0])))
    if nearby_npc(*observe(),driver,npc_id) is None:
        log(f'Waiting here for {npc_name} to walk past on his route; will talk to him when he arrives '
            f'(once round takes about {max(1,round(round_yards/WALK_YARDS/60))} min)')
    budget=patrol_sweep_budget(points)
    standstill.expect(budget)
    try:
        opened=wait_for_window(observe=observe,capture=capture,driver=driver,npc_name=npc_name,
            npc_id=npc_id,owner=owner,sleep=sleep,now=now,deadline=now()+budget,log=log,open_window=open_window,walk_up=walk_up)
    finally:
        standstill.expect(0)
    if opened is not None:
        return opened
    raise NpcTargetUnavailable(f'{npc_name}: patrol did not pass within verified interaction range')
