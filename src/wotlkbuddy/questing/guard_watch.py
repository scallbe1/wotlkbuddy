"""Observe ordinary spawn motion before committing to an objective pull."""
from functools import lru_cache
from pathlib import Path
from time import monotonic
import csv

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.pull_windows import guard_margins, distant_floor


@lru_cache(maxsize=4)
def routes(path,mtime):
    tracks={}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.reader(stream,delimiter='\t'):
            try:
                entry,mid,spawn,route,point=map(int,row[:5])
                p=Vec3(*map(float,row[5:8]))
            except (TypeError,ValueError):
                continue
            tracks.setdefault((mid,entry,spawn,route),{})[point]=p
    result={}
    for (mid,entry,_,_),points in tracks.items():
        ordered=[points[i] for i in sorted(points)]
        for a,b in zip(ordered,ordered[1:]):
            if a.distance_to(b)>1:
                result.setdefault((mid,entry),[]).append((a,b))
    return result


def load_routes(spawn_path,log):
    root=Path(spawn_path).parent if spawn_path else Path(__file__).resolve().parents[3]/'datadb'
    for name in ('CreaturePatrols.local.tsv','CreaturePatrols.tsv'):
        path=root/name
        if path.is_file():
            try:
                data=routes(path,path.stat().st_mtime_ns)
                log(f'Guard watch: waypoint hints for {len(data)} map/creature combinations, tracking live movement by GUID')
                return data
            except (OSError,ValueError,csv.Error) as exc:
                log(f'Guard watch: {exc}, using live movement')
    return {}


def on_route(p,legs):
    for a,b in legs:
        dx,dy,dz=b.x-a.x,b.y-a.y,b.z-a.z
        t=((p.x-a.x)*dx+(p.y-a.y)*dy+(p.z-a.z)*dz)/(dx*dx+dy*dy+dz*dz)
        t=max(0.,min(1.,t))
        if p.distance_to(Vec3(a.x+t*dx,a.y+t*dy,a.z+t*dz))<=1.5:
            return True
    return False


class GuardWatch:
    """Never treat the creature entry or a shared waypoint as proof of motion."""
    def __init__(self,driver,where,log):
        self.driver,self.where,self.log=driver,where,log
        driver.stationary_guards=set()
        self.initial={}
        self.labels={}
        self.clear={}
        self.waiting=False
        self.movers=set()
        self.patrol_samples=0
        self.previous={}
        self.driver.patrol_pair=frozenset()
        self.driver.patrol_choice=None
        self.ready=set()
        self.history=getattr(driver,'guard_motion',{})
        if not isinstance(self.history,dict):
            self.history={}
        self.history={k:v for k,v in self.history.items() if monotonic()-v[0]<45}
        driver.guard_motion=self.history
        self.tracks=getattr(driver,'guard_routes',{})
        if not isinstance(self.tracks,dict):
            self.tracks={}

    def classify(self,m):
        key=self.where.map_id,m.entry,m.guid
        now=monotonic()
        _,base,moved=self.history.get(key,(now,m.position,False))
        gap=base.distance_to(m.position)
        moved=moved or gap>.6
        self.history[key]=now,base,moved
        count=self.initial.get(key,0)+1
        self.initial[key]=count
        hint=on_route(m.position,self.tracks.get(key[:2],()))
        if moved:
            self.movers.add(m.guid)
            label='patrol'
        elif count>=(10 if hint else 5):
            label='stationary on patrol path' if hint else 'stationary guard'
        else:
            label='possible patrol' if hint else 'observing'
        if self.labels.get(m.guid)!=label and label!='observing':
            name=getattr(m,'name',None) or m.entry
            self.log(f'Guard watch: {name} {m.guid} {label}, moved {gap:.1f}y, '
                     f'{m.position.distance_to(self.where.position):.1f}y from player')
        self.labels[m.guid]=label
        return label

    def patrol_only(self,nearby,available):
        """Prefer the nearest exposed roamer. Selection still requires live authorization."""
        self.patrol_samples+=1
        origin=self.where.position
        shots=[m for m in nearby if m.guid in available and m.guid in self.movers]
        if not shots:
            self.previous={}
            if self.patrol_samples>=8:
                self.log('Patrol out of sight after eight checks, seeking a firing angle')
                return False
            return True
        previous=self.previous
        self.previous={}
        for mob in sorted(shots,key=lambda m:m.position.distance_to(origin)):
            margins=guard_margins(origin,mob,nearby)
            self.previous[mob.guid]=margins
            prior=previous.get(mob.guid)
            if prior is None or prior.keys()!=margins.keys():
                continue
            if all(min(*prior[g],*gap)>0 and all(b>=6 or b>=a-.2
                   for a,b in zip(prior[g],gap)) for g,gap in margins.items()):
                self.ready={mob.guid}
                self.driver.patrol_choice=(mob.guid,mob.entry)
                self.log(f'Isolated patrol {mob.name} {mob.guid} at '
                         f'{mob.position.distance_to(origin):.1f}y, checking pull')
                return False
        if self.patrol_samples>=8 and len(nearby)==2 and all(m.guid in self.movers for m in nearby):
            self.driver.patrol_pair=frozenset((m.guid,m.entry) for m in nearby)
            target=min(shots,key=lambda m:m.position.distance_to(origin))
            self.ready={target.guid}
            self.driver.patrol_choice=(target.guid,target.entry)
            self.log('Two patrols still together, checking both against the mage combat budget')
            return False
        return True

    def hold(self,enemies,candidates,behind):
        origin=self.where.position
        ids={g for _,g,_ in candidates}|{g for _,g in behind}
        nearby=[m for m in enemies if abs(m.position.z-origin.z)<=6 and m.position.distance_to(origin)<=40]
        labels={m.guid:self.classify(m) for m in nearby}
        self.driver.stationary_guards={g for g,label in labels.items() if label.startswith("stationary")}
        if any(d<=12 for d,*_ in (*candidates,*behind)):
            return False
        if any(labels.get(g) in ('observing','possible patrol') for g in ids):
            return True
        guards=[m for m in nearby if m.guid in ids and labels[m.guid].startswith('stationary')]
        available={g for _,g,_ in candidates}
        if not guards:
            return bool(ids & self.movers) and self.patrol_only(nearby,available)
        self.previous={}
        self.patrol_samples=0
        # An independent guard can be taken while a different pair is still covered.
        ready=set()
        for guard in guards:
            margins=guard_margins(origin,guard,nearby)
            overlap=any(min(margins[m.guid])<=0 for m in nearby if m.guid!=guard.guid
                        and labels[m.guid] in ('patrol','observing','possible patrol')
                        and not distant_floor(m,origin,guard))
            self.clear[guard.guid]=0 if overlap else self.clear.get(guard.guid,0)+1
            if self.clear[guard.guid]>=2:
                ready.add(guard.guid)
        if ready & available:
            self.ready=ready & available
            if self.waiting:
                self.log('Patrol clear twice, rechecking stationary guard before casting')
            return False
        return not ready or any(m.guid in available for m in guards)

    def observe(self,enemies,candidates,behind,sample):
        self.ready=set()
        if not self.hold(enemies,candidates,behind):
            return False
        if sample%12==4 and self.movers:
            if self.driver.stationary_guards:
                self.log('Waiting here for patrol separation before pulling a stationary guard')
            else:
                self.log('Watching patrols for a single pull')
            self.waiting=True
        return True
