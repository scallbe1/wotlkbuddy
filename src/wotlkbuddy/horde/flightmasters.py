"""Static flightmaster discovery from realm NPC flags and measured spawn data."""
from dataclasses import dataclass
from math import isfinite

FLIGHTMASTER_FLAG=0x2000


@dataclass(frozen=True)
class Flightmaster:
    entry: int
    name: str


@dataclass(frozen=True)
class FlightmasterCandidate:
    node: object
    master: Flightmaster
    spawn: object
    approach_yards: float


def flightmaster_rows(rows):
    """Convert realm creature_template records, not a hardcoded NPC list."""
    result={}
    for row in rows:
        entry=int(row['entry'])
        flags=int(row['npcflag'])
        name=row['name'].strip()
        if flags & FLIGHTMASTER_FLAG:
            if not 0<entry<2**24 or not name or entry in result:
                raise ValueError('Invalid or duplicate flightmaster template')
            result[entry]=Flightmaster(entry,name)
    return result


def nearby_flightmasters(network,masters,db,map_id,position,team,*,radius=120.,association=40.):
    """Associate a faction-compatible taxi node with an unambiguous NPC spawn.

    DBC points are not interaction targets. Use actual spawn coordinates and
    reject ambiguous associations rather than visiting the wrong NPC.
    """
    if not isfinite(radius) or not 0<radius<=600 or not 0<association<=80:
        raise ValueError('Invalid flightmaster search radius')
    result=[]
    for node in network.nearby(map_id,position,team,radius=radius+association):
        matches=[]
        for spawn in db.nearby(map_id,node.position,radius=association):
            master=masters.get(spawn.entry)
            if master and spawn.position.distance_to(node.position)<=association:
                matches.append((master,spawn))
        if len(matches)!=1:
            continue
        master,spawn=matches[0]
        distance=position.distance_to(spawn.position)
        if distance<=radius:
            result.append(FlightmasterCandidate(node,master,spawn,distance))
    return tuple(sorted(result,key=lambda c:(c.approach_yards,c.node.node_id)))
