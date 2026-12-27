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


def flightmaster_for_node(masters,db,node,*,association=40.,approach_from=None):
    """Associate one DBC node with an unambiguous NPC spawn, or return None.

    DBC points are not interaction targets, so the spawn's own coordinates are
    the visit target. Two different NPCs at one node is not a coin flip: return
    None and let the node wait rather than visiting the wrong NPC.
    """
    if not 0<association<=80:
        raise ValueError('Invalid flightmaster association radius')
    matches=[]
    for spawn in db.nearby(node.map_id,node.position,radius=association):
        master=masters.get(spawn.entry)
        if master and spawn.position.distance_to(node.position)<=association:
            matches.append((master,spawn))
    if len({m.name for m,_ in matches})!=1 or len({m.entry for m,_ in matches})!=len(matches):
        return None
    # One name twice is one NPC: Orgrimmar's second Doras (31426) is her copy in
    # a later phase of the world, which he never sees. The first has the lower entry.
    master,spawn=min(matches,key=lambda m:m[0].entry)
    origin=spawn.position if approach_from is None else approach_from
    return FlightmasterCandidate(node,master,spawn,origin.distance_to(spawn.position))


def nearby_flightmasters(network,masters,db,map_id,position,team,*,radius=120.,association=40.):
    """Associate a faction-compatible taxi node with an unambiguous NPC spawn."""
    if not isfinite(radius) or not 0<radius<=600:
        raise ValueError('Invalid flightmaster search radius')
    result=[]
    for node in network.nearby(map_id,position,team,radius=radius+association):
        candidate=flightmaster_for_node(masters,db,node,association=association,
            approach_from=position)
        if candidate is not None and candidate.approach_yards<=radius:
            result.append(candidate)
    return tuple(sorted(result,key=lambda c:(c.approach_yards,c.node.node_id)))
