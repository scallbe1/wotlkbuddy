"""Read the optional realm-exported quest object coordinates, not live identity."""
import csv
from functools import lru_cache
from math import isfinite
from pathlib import Path

from wotlkbuddy.game.types import Vec3


@lru_cache(maxsize=2)
def load_points(path,mtime_ns,size):
    if size>8*1024*1024:
        raise ValueError('Quest object spawn export exceeds bounded size')
    result={}
    with Path(path).open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.reader(stream,delimiter='\t'):
            if len(row)!=5:
                raise ValueError('Invalid quest object spawn row')
            entry,map_id=map(int,row[:2])
            point=Vec3(*map(float,row[2:]))
            if not 0<entry<2**24 or not 0<=map_id<=9999 or not all(
                    isfinite(v) for v in (point.x,point.y,point.z)):
                raise ValueError('Invalid quest object spawn identity/position')
            result.setdefault((entry,map_id),[]).append(point)
    return {key:tuple(points) for key,points in result.items()}


def object_search_points(db,entry,current,radius=600.):
    path=getattr(db,'path',None)
    if not path:
        return ()
    path=Path(path).with_name('QuestObjectSpawns.realm.tsv')
    if not path.is_file():
        return ()
    stat=path.stat()
    points=load_points(path,stat.st_mtime_ns,stat.st_size).get((entry,current.map_id),())
    return tuple(sorted((p for p in points if p.distance_to(current.position)<=radius),
                        key=lambda p:p.distance_to(current.position))[:40])
