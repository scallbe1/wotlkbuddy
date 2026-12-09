"""Session-scoped geographic backoff after repeated verified deaths."""
from dataclasses import dataclass,field
from time import monotonic

TTL=600.
RADIUS=45.
MIN_DEATHS=2


@dataclass
class DeathHazards:
    records: list = field(default_factory=list)

    def record(self,owner,map_id,point,*,now=monotonic):
        stamp=now()
        self.records[:]=[r for r in self.records if 0<=stamp-r[3]<TTL]
        # Corpse recovery may sample the same unreleased death many times.
        if any(o==owner and m==map_id and p.distance_to(point)<3 and stamp-t<15
               for o,m,p,t in self.records):
            return False
        self.records.append((owner,map_id,point,stamp))
        self.records[:]=self.records[-64:]
        return True

    def risky(self,owner,map_id,point,*,now=monotonic):
        stamp=now()
        return sum(o==owner and m==map_id and 0<=stamp-t<TTL
                   and p.distance_to(point)<=RADIUS and abs(p.z-point.z)<=8
                   for o,m,p,t in self.records)>=MIN_DEATHS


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
