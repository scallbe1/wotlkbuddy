"""Compare verified walking costs with advisory taxi and Hearthstone ETAs."""
from dataclasses import dataclass
from math import hypot,inf,isfinite

from wotlkbuddy.questing.hearth_travel import (
    FLIGHT_YARDS_PER_SECOND,HEARTH_SECONDS,RUN_YARDS_PER_SECOND,walking_cost)


@dataclass(frozen=True)
class TransportChoice:
    mode: str
    seconds: float
    price: int = 0
    source_id: int | None = None
    destination_id: int | None = None


def travel_choices(nav,network,*,map_id,origin,destination,known,team,cash,reserve=100,
                   hearth_anchor=None,flight_speed=FLIGHT_YARDS_PER_SECOND,boarding_seconds=25.,max_nodes=4,
                   danger=None,direct=None):
    """Bounded same-map comparison, not authority to buy a flight. direct: the walk's cost, when known.

    A flight that could not win over straight ground to and from it is left out: live
    20261230-170903 he stood 15 seconds comparing eight flight masters for a walk of 297 yards.

    Estimates flight duration from path geometry (no live speed guarantee).
    Walking access and egress must be complete Detour paths. A missing
    walking route is not assigned an invented travel cost.
    """
    if (not isfinite(flight_speed) or flight_speed<=0 or
            not isfinite(boarding_seconds) or boarding_seconds<0 or
            not 1<=max_nodes<=8 or reserve<0):
        raise ValueError('Invalid transport estimate limits')
    known=set(known)
    if direct is None:
        direct=walking_cost(nav,map_id,origin,destination,danger)
    choices=[] if direct is None else [TransportChoice('walk',direct/RUN_YARDS_PER_SECOND)]
    if hearth_anchor is not None:
        onward=walking_cost(nav,map_id,hearth_anchor,destination,danger)
        if onward is not None:
            choices.append(TransportChoice('hearth',HEARTH_SECONDS+onward/RUN_YARDS_PER_SECOND))
    nodes=[n for n in network.nodes.values() if n.node_id in known and
           n.map_id==map_id and n.supports(team)]
    sources=sorted(nodes,key=lambda n:n.position.distance_to(origin))[:max_nodes]
    targets=sorted(nodes,key=lambda n:n.position.distance_to(destination))[:max_nodes]
    ends={n.node_id:n.position for n in targets}

    def eta(walked,edge):
        return walked/RUN_YARDS_PER_SECOND+edge.yards/flight_speed+boarding_seconds
    flights=sorted(((eta(flat(origin,n.position)+flat(ends[edge.destination],destination),edge),n.position,edge)
                    for n in sources for edge in network.direct_options(n.node_id,known,team,cash,reserve=reserve)
                    if edge.destination in ends),key=lambda f:f[0])
    best=min((c.seconds for c in choices),default=inf)
    access,onward={},{}
    for least,master,edge in flights:
        if least>=best:
            break
        if edge.source not in access:
            access[edge.source]=walking_cost(nav,map_id,origin,master,danger)
        start=access[edge.source]
        if start is None or eta(start+flat(ends[edge.destination],destination),edge)>=best:
            continue
        if edge.destination not in onward:
            onward[edge.destination]=walking_cost(nav,map_id,ends[edge.destination],destination,danger)
        if onward[edge.destination] is None:
            continue
        seconds=eta(start+onward[edge.destination],edge)
        best=min(best,seconds)
        choices.append(TransportChoice('flight',seconds,edge.price,edge.source,edge.destination))
    return tuple(sorted(choices,key=lambda c:(c.seconds,c.price,c.mode)))


def flat(a,b):
    """No way is shorter; a lift goes up and down without a step of walking."""
    return hypot(a.x-b.x,a.y-b.y)


def choose_transport(choices,*,minimum_saving=30.):
    """Prefer walking when the best shortcut saves little time."""
    if not choices:
        return None
    best=min(choices,key=lambda c:(c.seconds,c.price))
    walk=next((c for c in choices if c.mode=='walk'),None)
    if walk is not None and best.mode!='walk' and walk.seconds-best.seconds<minimum_saving:
        return walk
    return best
