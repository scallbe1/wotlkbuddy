"""Session-scoped geographic backoff after repeated verified deaths."""
from dataclasses import dataclass,field
from time import monotonic

TTL=600.
# Errands remember deaths longer than objectives do: the three Ambermill
# deaths were 27 and 16 minutes apart.
ERRAND_MEMORY=2700.
RADIUS=45.
MIN_DEATHS=2


@dataclass
class DeathHazards:
    records: list = field(default_factory=list)

    def record(self,owner,map_id,point,*,now=monotonic):
        stamp=now()
        self.records[:]=[r for r in self.records if 0<=stamp-r[3]<ERRAND_MEMORY]
        # Corpse recovery may sample the same unreleased death many times.
        if any(o==owner and m==map_id and p.distance_to(point)<3 and stamp-t<15
               for o,m,p,t in self.records):
            return False
        self.records.append((owner,map_id,point,stamp))
        self.records[:]=self.records[-64:]
        return True

    def sites(self,owner,map_id,*,now=monotonic):
        """Where this character died on this map within the memory window."""
        stamp=now()
        return tuple(p for o,m,p,t in self.records if o==owner and m==map_id and 0<=stamp-t<ERRAND_MEMORY)

    def risky(self,owner,map_id,point,*,now=monotonic):
        stamp=now()
        return sum(o==owner and m==map_id and 0<=stamp-t<TTL
                   and p.distance_to(point)<=RADIUS and abs(p.z-point.z)<=8
                   for o,m,p,t in self.records)>=MIN_DEATHS


# An optional errand (potions) never passes a place this character just died:
# three potion walks to Wallace the Blind crossed the same Dalaran Apprentice
# camp near Ambermill and each one ended in a death there.
ERRAND_CLEARANCE=60.


def segment_distance(start,end,point):
    """Horizontal distance from `point` to the segment start-end."""
    dx,dy=end.x-start.x,end.y-start.y
    span=dx*dx+dy*dy
    t=0. if span<=0 else max(0.,min(1.,((point.x-start.x)*dx+(point.y-start.y)*dy)/span))
    return ((start.x+t*dx-point.x)**2+(start.y+t*dy-point.y)**2)**.5


def errand_crosses_death(memory,owner,map_id,origin,destination):
    """The death site an errand's straight line passes near, or None."""
    if memory is None:
        return None
    return next((site for site in memory.sites(owner,map_id)
                 if segment_distance(origin,destination,site)<=ERRAND_CLEARANCE),None)


def objective_risky(memory,profile,state,current,candidate):
    """Only defer an objective when every explicit hotspot is in a death cluster."""
    if memory is None:
        return False
    step=profile.steps[candidate.profile_step-1]
    points=[p for q in profile.quests if q.quest_id==candidate.quest_id
            for spec in q.objectives if spec.entry==step.entry and spec.kind==step.objective_type
            for p in spec.hotspots]
    return bool(points) and all(memory.risky(state.player.guid,current.map_id,p) for p in points)


def risky_receivers(memory,profile,state,current):
    if memory is None:
        return set()
    result=set()
    for step in profile.steps:
        if (step.kind=='turnin' and step.supported and step.world_position is not None
                and memory.risky(state.player.guid,current.map_id,step.world_position)):
            result.add(step.quest_id)
    return result
