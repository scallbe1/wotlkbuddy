"""Fallback ghost recovery using realm taxi nodes and verified route prefixes."""
from dataclasses import dataclass,field
from math import hypot
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.questing.ghost_exploration import GhostExplorer,route_cost


@dataclass(frozen=True)
class RecoveryWaypoint:
    name: str
    position: Vec3
    kind: str


def realm_waypoints(db,where,team):
    if team is None:
        return ()
    from wotlkbuddy.navigation.taxi_network import TaxiNetwork
    network=TaxiNetwork.load(db.path.parent/'realm-source'/'dbc.tar.gz')
    # Quest NPCs may be deep inside buildings. Outdoor transport references
    # are only a fallback after corpse-directed routes fail.
    return tuple(RecoveryWaypoint(n.name,n.position,'taxi node')
                 for n in network.nearby(where.map_id,where.position,team,radius=1600))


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
            from wotlkbuddy.questing.ghost_staging import verified_local_path
            return verified_local_path(nav,map_id,origin,b),complete
    if complete:
        return path,True
    from wotlkbuddy.questing.ghost_staging import verified_local_path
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
    known_corpse: tuple|None=None

    def claim_stage(self,origin):
        from wotlkbuddy.questing.ghost_staging import GhostRouteExhausted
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
        options.sort(key=lambda p:hypot(p.position.x-marker.x,p.position.y-marker.y))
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
            from wotlkbuddy.questing.ghost_staging import remaining,staged_ghost_path
            gain=remaining(origin,marker)-remaining(path[-1],marker)
            if gain<15:
                # A backward detour must prove an onward escape, not merely
                # reach an unrelated destination.
                onward=staged_ghost_path(nav,path[-1],marker,supervise=supervise,
                    visited=(*self.visited,origin))
                if not onward or remaining(origin,marker)-remaining(onward[-1],marker)<15:
                    self.rejected.add(candidate)
                    if candidate==self.active:
                        self.active=None
                    continue
            ranked.append((not complete,route_cost(path,origin,marker),candidate,path))
        if not ranked:
            return None
        _,_,self.active,path=min(ranked,key=lambda item:item[:2])
        log(f'Ghost strategic waypoint: {self.active.name} ({self.active.kind}), '
            f'{origin.distance_to(self.active.position):.1f}y away; '
            f'verified travel segment {origin.distance_to(path[-1]):.1f}y')
        return path


def resolve_session_ghost(args,db,state,position,*,known_corpse=None,pid=None,**kwargs):
    """Retain visited points and active destination across recovery restarts."""
    from wotlkbuddy.questing.ghost_staging import resolve_with_ghost_staging
    # The session clears this record on verified fresh death/resurrection.
    # Zone-map marker rounding must not restart the same death run.
    key=(state.player.guid,position.map_id)
    record=getattr(args,'_ghost_waypoint_recovery',None)
    if record is None or record[0]!=key:
        record=(key,GhostRecoveryMemory())
        args._ghost_waypoint_recovery=record
    memory=record[1]
    if known_corpse is not None:
        memory.known_corpse=tuple(known_corpse)
    elif memory.known_corpse is None:
        from wotlkbuddy.live.corpse_position import corroborated_client_corpse
        from wotlkbuddy.questing.session_checkpoint import restore_death_checkpoint
        log=kwargs.get('log',lambda _:None)
        if pid:
            memory.known_corpse=corroborated_client_corpse(state,position,pid=pid,log=log)
        if memory.known_corpse is None:
            memory.known_corpse=restore_death_checkpoint(args,state,position,log)
    from wotlkbuddy.live.faction_catalog import character_team
    team=character_team(state)
    return resolve_with_ghost_staging(state,position,recovery_memory=memory,
        anchors=lambda where:realm_waypoints(db,where,team),known_corpse=memory.known_corpse,**kwargs)
