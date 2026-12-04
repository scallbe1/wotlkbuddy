"""Strategic ghost recovery using realm taxi nodes and quest NPC spawn references."""
from dataclasses import dataclass,field
from math import hypot
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.horde.ghost_exploration import GhostExplorer,route_cost


@dataclass(frozen=True)
class RecoveryWaypoint:
    name: str
    position: Vec3
    kind: str


def realm_waypoints(db,where):
    from wotlkbuddy.navigation.taxi_network import TaxiNetwork
    from wotlkbuddy.horde.quest_relations import load_quest_relations
    data=db.path.parent
    network=TaxiNetwork.load(data/'realm-source'/'dbc.tar.gz')
    nodes=[RecoveryWaypoint(n.name,n.position,'taxi node')
           for n in network.nearby(where.map_id,where.position,'horde',radius=1600)]
    relations=load_quest_relations(data)
    entries={r.entry for r in relations.rows if r.kind=='creature'}
    spawns=db.recovery_waypoints(where.map_id,where.position,entries)
    # Spatial diversity prevents one settlement's clustered NPCs consuming
    # every search slot. These are reference destinations, not safe areas.
    points=list(nodes)
    for spawn in spawns:
        if all(spawn.position.distance_to(p.position)>45 for p in points):
            points.append(RecoveryWaypoint(f'NPC {spawn.entry}',spawn.position,'quest NPC'))
    return tuple(points)


def route_to_waypoint(nav,map_id,origin,target,supervise):
    """Use complete routes or independently verified useful local prefixes."""
    supervise()
    point=nav.nearest_point(map_id,target)
    if point is None or point.distance_to(target)>8:
        return None,False
    raw=nav.find_path(map_id,origin,point)
    supervise()
    if not raw or raw[0].distance_to(origin)>2 or len(raw)<2:
        return None,False
    complete=raw[-1].distance_to(point)<=3
    try:
        path=validate_nav_path(raw,origin,raw[-1],max_distance=2400,max_step=9)
    except LiveControlError:
        return None,False
    if not complete and path[-1].distance_to(origin)<35:
        return None,False
    # A long route can exceed the travel slice; retain the strategic
    # destination and independently verify a bounded prefix.
    length=0.
    for i,(a,b) in enumerate(zip(path,path[1:]),1):
        length+=a.distance_to(b)
        if length>=200 and i<len(path)-1:
            from wotlkbuddy.horde.ghost_staging import verified_local_path
            return verified_local_path(nav,map_id,origin,b),complete
    if complete:
        return path,True
    from wotlkbuddy.horde.ghost_staging import verified_local_path
    return verified_local_path(nav,map_id,origin,path[-1]),False


@dataclass
class GhostRecoveryMemory:
    visited: list=field(default_factory=list)
    explorer: GhostExplorer=field(default_factory=GhostExplorer)
    stages: int=0
    active: RecoveryWaypoint|None=None
    rejected: set=field(default_factory=set)
    catalog: tuple|None=None
    catalog_origin: Vec3|None=None

    def claim_stage(self,origin):
        from wotlkbuddy.horde.ghost_staging import GhostRouteExhausted
        if self.stages>=40:
            raise GhostRouteExhausted('Autonomous strategic ghost recovery exhausted 40 stages')
        self.stages+=1

    def reject_active(self):
        if self.active is not None:
            self.rejected.add(self.active)
            self.active=None

    def record_arrival(self,point):
        self.visited.append(point)
        if self.active is not None and point.distance_to(self.active.position)<=12:
            self.reject_active()

    def waypoint_route(self,nav,where,marker,anchors,*,supervise,log):
        if anchors is None:
            return None
        if self.catalog is None or where.position.distance_to(self.catalog_origin)>250:
            self.catalog=tuple(anchors(where))
            self.catalog_origin=where.position
            self.rejected.clear()
        origin=where.position
        options=[p for p in self.catalog if p not in self.rejected
                 and 20<origin.distance_to(p.position)<=1800]
        options.sort(key=lambda p:(p.kind!='taxi node',origin.distance_to(p.position)))
        if self.active is not None:
            options=[self.active,*[p for p in options if p!=self.active]]
        ranked=[]
        for candidate in options[:24]:
            path,complete=route_to_waypoint(nav,where.map_id,origin,candidate.position,supervise)
            if (not path or path[-1].distance_to(origin)<15 or
                    any(path[-1].distance_to(v)<15 for v in self.visited)):
                self.rejected.add(candidate)
                if candidate==self.active:
                    self.active=None
                continue
            if candidate==self.active:
                log(f'Ghost strategic waypoint: continuing toward {candidate.name}')
                return path
            ranked.append((not complete,route_cost(path,origin,marker),candidate,path))
        if not ranked:
            return None
        _,_,self.active,path=min(ranked,key=lambda item:item[:2])
        log(f'Ghost strategic waypoint: {self.active.name} ({self.active.kind}), '
            f'{origin.distance_to(self.active.position):.1f}y away; '
            f'verified travel segment {origin.distance_to(path[-1]):.1f}y')
        return path


def resolve_session_ghost(args,db,state,position,*,known_corpse=None,**kwargs):
    """Retain visited points and active destination across recovery restarts."""
    from wotlkbuddy.horde.ghost_staging import resolve_with_ghost_staging
    death=state.death_state
    key=(state.player.guid,position.map_id,tuple(known_corpse) if known_corpse is not None else
         (death.corpse_map_name,round(death.corpse_map_x or 0,4),round(death.corpse_map_y or 0,4)))
    record=getattr(args,'_ghost_waypoint_recovery',None)
    if record is None or record[0]!=key:
        record=(key,GhostRecoveryMemory())
        args._ghost_waypoint_recovery=record
    return resolve_with_ghost_staging(state,position,recovery_memory=record[1],
        anchors=lambda where:realm_waypoints(db,where),known_corpse=known_corpse,**kwargs)
