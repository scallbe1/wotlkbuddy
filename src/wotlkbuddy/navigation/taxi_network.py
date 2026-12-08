"""Read-only WotLK taxi graph; static candidates are not flight authorization.

Field layouts: AzerothCore DBCfmt.h (TaxiNodes, TaxiPath, TaxiPathNode).
The two mount columns are Horde then Alliance. Live taxi UI must verify
availability, faction, discovery, route, fare and boarding before any input.
"""
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from struct import pack, unpack, unpack_from, iter_unpack
import tarfile

from wotlkbuddy.game.types import Vec3

MAX_DBC_BYTES=16*1024*1024


def dbc_data(source,name):
    source=Path(source)
    if source.is_dir():
        with (source/name).open('rb') as stream:
            data=stream.read(MAX_DBC_BYTES+1)
    else:
        with tarfile.open(source,'r:gz') as archive:
            matches=[m for m in archive.getmembers()
                     if m.isfile() and Path(m.name).name==name]
            if len(matches)!=1 or matches[0].size>MAX_DBC_BYTES:
                raise ValueError(f'{name}: missing, ambiguous or oversized DBC')
            with archive.extractfile(matches[0]) as stream:
                data=stream.read(MAX_DBC_BYTES+1)
    if len(data)>MAX_DBC_BYTES:
        raise ValueError(f'{name}: oversized DBC')
    return data


def read_table(source,name,width):
    data=dbc_data(source,name)
    if len(data)<20:
        raise ValueError(f'{name}: truncated header')
    magic,count,fields,size,strings=unpack_from('<4s4I',data)
    end=20+count*size
    if (magic!=b'WDBC' or fields!=width or size!=width*4 or not count
            or strings<1 or len(data)!=end+strings):
        raise ValueError(f'{name}: incompatible DBC layout')
    rows=tuple(iter_unpack(f'<{width}I',data[20:end]))
    if len({r[0] for r in rows})!=count:
        raise ValueError(f'{name}: duplicate record IDs')
    return rows,data[end:]


def text_at(strings,offset):
    if not 0<=offset<len(strings):
        raise ValueError('DBC string offset out of bounds')
    end=strings.find(b'\0',offset)
    if end<0:
        raise ValueError('Unterminated DBC string')
    return strings[offset:end].decode('utf-8')


def vector(fields):
    coords=unpack('<3f',pack('<3I',*fields))
    if not all(isfinite(v) for v in coords):
        raise ValueError('Nonfinite taxi coordinates')
    return Vec3(*coords)


@dataclass(frozen=True)
class TaxiNode:
    node_id: int
    map_id: int
    position: Vec3
    name: str
    mounts: tuple

    def supports(self,team):
        if team not in ('horde','alliance'):
            return False
        return bool(self.mounts[team=='alliance'] not in (0,32981))


MIN_ZONE_LABEL = 5


def same_zone(node_name, zone_name):
    """Whether a node label belongs to the zone the client reports.

    Node labels are free text and usually carry the zone last ('The Sepulcher,
    Silverpine Forest'), and the label is often shorter than the real zone name
    ('Undercity, Tirisfal' while the client says 'Tirisfal Glades'), so a shared
    prefix counts. Labels with no zone part ('Filming') match nothing. Wrong
    answers are safe here: a sweep only ever learns a node it walked to and read
    live, so a missed label delays discovery and a wrong one is never recorded.
    """
    zone=(zone_name or '').strip().casefold()
    if len(zone)<MIN_ZONE_LABEL:
        return False
    labels=[part.strip().casefold() for part in node_name.split(',')
            if len(part.strip())>=MIN_ZONE_LABEL]
    return any(label==zone or label.startswith(zone) or zone.startswith(label)
               for label in labels)


@dataclass(frozen=True)
class TaxiEdge:
    path_id: int
    source: int
    destination: int
    price: int
    yards: float


@dataclass(frozen=True)
class TaxiNetwork:
    nodes: dict
    edges: tuple

    @classmethod
    def load(cls,source):
        rows,strings=read_table(source,'TaxiNodes.dbc',24)
        nodes={r[0]:TaxiNode(r[0],r[1],vector(r[2:5]),
                 next((text_at(strings,o) for o in r[5:21] if o),''),tuple(r[22:24]))
               for r in rows}
        paths,_=read_table(source,'TaxiPath.dbc',4)
        points,_=read_table(source,'TaxiPathNode.dbc',11)
        groups=defaultdict(list)
        for row in points:
            groups[row[1]].append((row[2],row[3],vector(row[4:7])))
        edges=[]
        for path_id,start,end,price in paths:
            # Exclude free scripted paths and cross-map segments from the
            # conservative paid, same-map flight candidate graph.
            if not price or start not in nodes or end not in nodes or start==end:
                continue
            points=sorted(groups.get(path_id,()),key=lambda p:p[0])
            if len(points)<2 or [p[0] for p in points]!=list(range(len(points))):
                continue
            if nodes[start].map_id!=nodes[end].map_id or any(
                    p[1]!=nodes[start].map_id for p in points):
                continue
            yards=sum(a[2].distance_to(b[2]) for a,b in zip(points,points[1:]))
            if yards>0:
                edges.append(TaxiEdge(path_id,start,end,price,yards))
        return cls(nodes,tuple(edges))

    def nearby(self,map_id,position,team,*,radius=120.):
        active={n for e in self.edges for n in (e.source,e.destination)}
        candidates=[n for n in self.nodes.values() if n.node_id in active
                    and n.map_id==map_id and n.supports(team)
                    and n.position.distance_to(position)<=radius]
        return tuple(sorted(candidates,key=lambda n:n.position.distance_to(position)))

    def nodes_in_zone(self,zone_name,team,*,known=frozenset(),map_id=None,require_route=True):
        """Every team node the client would place in `zone_name`, however far.

        Discovery wants the whole list rather than the node he is standing on, so
        this is deliberately not distance-bounded. Nodes with no paid route are
        excluded by default: a bat that never arrives is not a node worth walking
        to, and quest-only flight paths would otherwise fill the list with
        scripted one-off rides.
        """
        active={n for e in self.edges for n in (e.source,e.destination)}
        found=[n for n in self.nodes.values()
               if n.node_id not in known and n.supports(team)
               and (map_id is None or n.map_id==map_id)
               and (not require_route or n.node_id in active)
               and same_zone(n.name,zone_name)]
        return tuple(sorted(found,key=lambda n:n.node_id))

    def direct_options(self,source,known,team,cash,*,reserve=0):
        """Only candidates between already-discovered, team-compatible nodes."""
        known=set(known)
        if source not in known or source not in self.nodes or not self.nodes[source].supports(team):
            return ()
        return tuple(e for e in self.edges if e.source==source and e.destination in known
                     and self.nodes[e.destination].supports(team)
                     and e.price<=max(0,cash-reserve))
