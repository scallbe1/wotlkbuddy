"""Offline static VMAP 4.8 collision reader.

Format: AzerothCore Collision/Maps/MapTree.cpp, Models/ModelInstance.cpp,
Models/WorldModel.cpp and BoundingIntervalHierarchy.cpp. Only tiled maps
are supported. Missing/unsupported geometry is UNKNOWN, never clear LOS.
This is not the server's dynamic gameobject or spell-validation engine.
"""
from dataclasses import dataclass
from functools import cached_property, lru_cache
from math import cos, sin, radians, isfinite
from pathlib import Path
from struct import unpack_from, calcsize
from collections import defaultdict
from itertools import product
import os
import tarfile
from wotlkbuddy.navigation.geography_source import geography_directory, read_member

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_terrain import GRID, grid_coordinates

MAGIC=b'VMAP_4.8'
MID=32*GRID
MAX_BYTES=64*1024*1024
MAX_ARCHIVE_BYTES=128*1024*1024


class GeometryUnavailable(ValueError):
    pass


class Reader:
    def __init__(self,data):
        self.data=data
        self.pos=0

    def take(self,n):
        if n<0 or self.pos+n>len(self.data):
            raise GeometryUnavailable('Truncated VMAP')
        start=self.pos
        self.pos+=n
        return self.data[start:self.pos]

    def unpack(self,fmt):
        return unpack_from('<'+fmt,self.take(calcsize('<'+fmt)))

    def u32(self):
        return self.unpack('I')[0]

    def count(self,limit=2_000_000):
        n=self.u32()
        if n>limit:
            raise GeometryUnavailable('VMAP count outside bounds')
        return n

    def tag(self,expected):
        if self.take(len(expected))!=expected:
            raise GeometryUnavailable('Unsupported VMAP chunk: '+repr(expected))

    def finish(self):
        if self.pos!=len(self.data):
            raise GeometryUnavailable('Unexpected VMAP trailing data')


def skip_bih(reader):
    reader.take(24)
    reader.take(4*reader.count(8_000_000))
    n=reader.count()
    reader.take(4*n)
    return n


def tree_count(data):
    reader=Reader(data)
    reader.tag(MAGIC)
    if reader.take(1)!=b'\x01':
        raise GeometryUnavailable('Only tiled VMAP maps supported')
    reader.tag(b'NODE')
    n=skip_bih(reader)
    reader.tag(b'GOBJ')
    reader.finish()
    return n


@dataclass(frozen=True)
class Spawn:
    flags: int
    ident: int
    position: tuple
    rotation: tuple
    scale: float
    name: str


def read_tile(data,primitive_count=None):
    reader=Reader(data)
    reader.tag(MAGIC)
    spawns=[]
    for _ in range(reader.count(100_000)):
        flags,_,ident=reader.unpack('IHI')
        position=reader.unpack('3f')
        rotation=reader.unpack('3f')
        scale=reader.unpack('f')[0]
        if flags&~7 or not all(isfinite(v) for v in (*position,*rotation,scale)) or scale<=0:
            raise GeometryUnavailable('Invalid VMAP placement')
        if flags&4:
            reader.take(24)
        name=reader.take(reader.count(512)).decode('utf-8').rstrip(chr(0))
        if not name or chr(0) in name or '/' in name or chr(92) in name or name in ('.','..'):
            raise GeometryUnavailable('Unsupported VMAP model name')
        ref=reader.u32()
        if primitive_count is not None and ref>=primitive_count:
            raise GeometryUnavailable('Invalid VMAP tree reference')
        spawns.append(Spawn(flags,ident,position,rotation,scale,name))
    reader.finish()
    return tuple(spawns)


def read_group(reader):
    reader.take(32)  # AABox, MOGP flags, group WMO ID
    reader.tag(b'VERT')
    size=reader.u32()
    count=reader.count()
    if size!=4+12*count:
        raise GeometryUnavailable('Invalid VMAP vertex chunk')
    vertices=tuple(reader.unpack('3f') for _ in range(count))
    if not all(isfinite(v) for vertex in vertices for v in vertex):
        raise GeometryUnavailable('Invalid VMAP vertex')
    if not count:
        return ()
    reader.tag(b'TRIM')
    size=reader.u32()
    count=reader.count()
    if size!=4+12*count:
        raise GeometryUnavailable('Invalid VMAP triangle chunk')
    triangles=[]
    for _ in range(count):
        indices=reader.unpack('3I')
        if max(indices)>=len(vertices):
            raise GeometryUnavailable('Invalid VMAP vertex index')
        triangles.append(tuple(vertices[i] for i in indices))
    reader.tag(b'MBIH')
    skip_bih(reader)
    reader.tag(b'LIQU')
    reader.take(reader.u32())
    return tuple(triangles)


def read_model(data):
    reader=Reader(data)
    reader.tag(MAGIC)
    reader.tag(b'WMOD')
    if reader.u32()!=8:
        raise GeometryUnavailable('Invalid VMAP model header')
    reader.u32()  # root WMO ID
    if reader.pos==len(data):
        return ()
    reader.tag(b'GMOD')
    triangles=[]
    for _ in range(reader.count(20_000)):
        triangles.extend(read_group(reader))
        if len(triangles)>2_000_000:
            raise GeometryUnavailable('Too many collision triangles')
    reader.tag(b'GBIH')
    skip_bih(reader)
    reader.finish()
    return tuple(triangles)


def world_vertex(vertex,spawn):
    """Rz(rot.y) Ry(rot.x) Rx(rot.z), scale, translate, reflect VMAP XY."""
    x,y,z=vertex
    a,b,c=map(radians,(spawn.rotation[1],spawn.rotation[0],spawn.rotation[2]))
    y,z=y*cos(c)-z*sin(c),y*sin(c)+z*cos(c)
    x,z=x*cos(b)+z*sin(b),-x*sin(b)+z*cos(b)
    x,y=x*cos(a)-y*sin(a),x*sin(a)+y*cos(a)
    p=spawn.position
    return Vec3(MID-p[0]-x*spawn.scale,MID-p[1]-y*spawn.scale,p[2]+z*spawn.scale)


def sub(a,b):
    return (a.x-b.x,a.y-b.y,a.z-b.z)


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


def triangle_hit(start,end,triangle):
    """Two-sided Moller-Trumbore segment intersection; return fractional hit."""
    a,b,c=triangle
    direction=sub(end,start)
    e1,e2=sub(b,a),sub(c,a)
    p=cross(direction,e2)
    det=dot(e1,p)
    if abs(det)<1e-9:
        return None
    offset=sub(start,a)
    u=dot(offset,p)/det
    q=cross(offset,e1)
    v=dot(direction,q)/det
    t=dot(e2,q)/det
    return t if u>=-1e-7 and v>=-1e-7 and u+v<=1.0000001 and -1e-7<=t<=1.0000001 else None


def cells(points,spacing=16.):
    ranges=[]
    for axis in ('x','y','z'):
        values=[getattr(p,axis) for p in points]
        ranges.append(range(int(min(values)//spacing),int(max(values)//spacing)+1))
    return product(*ranges)


class CollisionMesh:
    def __init__(self,triangles):
        self.triangles=tuple(triangles)
        self.index=defaultdict(list)
        self.large=[]
        self.boxes={}
        for i,tri in enumerate(self.triangles):
            # Avoid exploding the spatial index for huge model triangles.
            if any(max(getattr(p,a) for p in tri)-min(getattr(p,a) for p in tri)>128
                   for a in ('x','y','z')):
                self.large.append(i)
                continue
            for cell in cells(tri):
                self.index[cell].append(i)

    def hit(self,start,end):
        ids=set(self.large)
        for cell in cells((start,end)):
            ids.update(self.index.get(cell,()))
        return min((hit for i in self.touching(ids,start,end)
                    if (hit:=triangle_hit(start,end,self.triangles[i])) is not None),default=None)

    def touching(self,ids,start,end):
        """Triangles whose box meets the segment's: one line of sight took 26 ms without this."""
        x0,x1=sorted((start.x,end.x)); y0,y1=sorted((start.y,end.y)); z0,z1=sorted((start.z,end.z))
        x0-=.01; y0-=.01; z0-=.01; x1+=.01; y1+=.01; z1+=.01
        for i in ids:
            box=self.boxes.get(i)
            if box is None:
                a,b,c=self.triangles[i]
                box=self.boxes[i]=(min(a.x,b.x,c.x),max(a.x,b.x,c.x),min(a.y,b.y,c.y),
                                   max(a.y,b.y,c.y),min(a.z,b.z,c.z),max(a.z,b.z,c.z))
            if (box[0]<=x1 and box[1]>=x0 and box[4]<=z1 and box[5]>=z0 and box[2]<=y1 and box[3]>=y0):
                yield i


class VmapAtlas:
    """Read from an extracted data directory or a scoped geography tar.gz."""
    def __init__(self,source):
        self.source=Path(source)

    @cached_property
    def archive_members(self):
        """Decode a scoped gzip archive once, with strict memory bounds."""
        members={}
        total=0
        with tarfile.open(self.source,'r|*') as tar:
            for member in tar:
                if not member.name.startswith('vmaps/'):
                    continue
                name=member.name[len('vmaps/'):]
                if (not member.isfile() or not name or '/' in name
                        or chr(92) in name or name in ('.','..')
                        or member.size>MAX_BYTES or name in members):
                    raise GeometryUnavailable('Invalid VMAP archive member')
                total+=member.size
                if total>MAX_ARCHIVE_BYTES:
                    raise GeometryUnavailable('VMAP archive exceeds memory budget')
                stream=tar.extractfile(member)
                if stream is None:
                    raise GeometryUnavailable('Unreadable VMAP archive member')
                data=stream.read()
                if len(data)!=member.size:
                    raise GeometryUnavailable('Truncated VMAP archive member')
                members[name]=data
        return members

    @lru_cache(maxsize=128)
    def read(self,name):
        if self.source.is_dir():
            try:
                return read_member(self.source,'vmaps/'+name,MAX_BYTES)
            except FileNotFoundError:
                # Realm exports sometimes retain the raw model filename.
                # Only try the exact name without the appended .vmo suffix.
                if not name.endswith('.vmo'):
                    raise
                return read_member(self.source,'vmaps/'+name[:-4],MAX_BYTES)
        return self.archive_members[name]

    @lru_cache(maxsize=4)
    def primitives(self,map_id):
        return tree_count(self.read(f'{map_id:03d}.vmtree'))

    @lru_cache(maxsize=64)
    def model(self,name):
        return read_model(self.read(name+'.vmo'))

    @lru_cache(maxsize=12)
    def tile(self,map_id,ix,iy):
        spawns=read_tile(self.read(f'{map_id:03d}_{iy:02d}_{ix:02d}.vmtile'),self.primitives(map_id))
        triangles=[]
        for spawn in spawns:
            triangles.extend(tuple(world_vertex(v,spawn) for v in tri) for tri in self.model(spawn.name))
            if len(triangles)>2_000_000:
                raise GeometryUnavailable('Tile exceeds collision budget')
        return CollisionMesh(triangles)

    def clear(self,map_id,start,end):
        """True/False/None for static model visibility; never infer missing=clear."""
        if start.distance_to(end)>100 or not all(isfinite(v) for p in (start,end) for v in (p.x,p.y,p.z)):
            return None
        a,b=grid_coordinates(start.x,start.y),grid_coordinates(end.x,end.y)
        if a is None or b is None:
            return None
        try:
            for ix in range(min(a[0],b[0]),max(a[0],b[0])+1):
                for iy in range(min(a[1],b[1]),max(a[1],b[1])+1):
                    if self.tile(map_id,ix,iy).hit(start,end) is not None:
                        return False
        except (OSError,ValueError,KeyError,tarfile.TarError):
            return None
        return True


@lru_cache(maxsize=1)
def default_vmap_atlas():
    """Opt-in for live validation; a missing local archive is unknown."""
    if os.environ.get('WOTLKBUDDY_STATIC_COLLISION')!='1':
        return None
    override=os.environ.get('WOTLKBUDDY_COLLISION_ARCHIVE')
    if override:
        source=Path(override).expanduser()
        return VmapAtlas(source) if source.is_file() or (source/'vmaps').is_dir() else None
    return geography_atlas()


def geography_atlas():
    """The realm export in datadb/geography, or None when it is not there."""
    root=geography_directory()
    if root is not None and (root/'vmaps').is_dir() and (root/'mmaps').is_dir():
        return VmapAtlas(root)
    return None
