"""Compare verified walking costs with advisory taxi and Hearthstone ETAs."""
from dataclasses import dataclass
from math import isfinite

from wotlkbuddy.questing.hearth_travel import walking_cost,RUN_YARDS_PER_SECOND,HEARTH_SECONDS


@dataclass(frozen=True)
class TransportChoice:
    mode: str
    seconds: float
    price: int = 0
    source_id: int | None = None
    destination_id: int | None = None


def travel_choices(nav,network,*,map_id,origin,destination,known,team,cash,reserve=100,
                   hearth_anchor=None,flight_speed=28.,boarding_seconds=25.,max_nodes=4,
                   danger=None):
    """Bounded same-map comparison, not authority to buy a flight.

    Estimates flight duration from path geometry (no live speed guarantee).
    Walking access and egress must be complete Detour paths. A missing
    walking route is not assigned an invented travel cost.
    """
    if (not isfinite(flight_speed) or flight_speed<=0 or
            not isfinite(boarding_seconds) or boarding_seconds<0 or
            not 1<=max_nodes<=8 or reserve<0):
        raise ValueError('Invalid transport estimate limits')
    known=set(known)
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
    access={n.node_id:walking_cost(nav,map_id,origin,n.position,danger) for n in sources}
    onward={n.node_id:walking_cost(nav,map_id,n.position,destination,danger) for n in targets}
    for n in sources:
        start=access[n.node_id]
        if start is None:
            continue
        for edge in network.direct_options(n.node_id,known,team,cash,reserve=reserve):
            end=onward.get(edge.destination)
            if end is None:
                continue
            eta=(start+end)/RUN_YARDS_PER_SECOND+edge.yards/flight_speed+boarding_seconds
            choices.append(TransportChoice('flight',eta,edge.price,edge.source,edge.destination))
    return tuple(sorted(choices,key=lambda c:(c.seconds,c.price,c.mode)))


def choose_transport(choices,*,minimum_saving=30.):
    """Prefer walking when the best shortcut saves little time."""
    if not choices:
        return None
    best=min(choices,key=lambda c:(c.seconds,c.price))
    walk=next((c for c in choices if c.mode=='walk'),None)
    if walk is not None and best.mode!='walk' and walk.seconds-best.seconds<minimum_saving:
        return walk
    return best
