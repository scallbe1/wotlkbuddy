"""Read-only AzerothCore MMAP v20 / Detour v7 detail surfaces.

Validated against the realm's 64-bit dtPolyRef tiles and upstream
DetourNavMesh.h / DetourNavMeshBuilder.cpp. This is not a pathfinder or
collision/LOS engine. Detour (Y,Z,X) is converted to WoW world (X,Y,Z).
"""
from collections import defaultdict
from functools import lru_cache
from math import floor,isfinite
from pathlib import Path
from struct import unpack_from,error as StructError
import tarfile
from wotlkbuddy.navigation.geography_source import geography_directory, read_member

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_terrain import grid_coordinates

MAX_BYTES=16*1024*1024
CELL=16.


def world_vertex(data,offset):
    y,z,x=unpack_from('<3f',data,offset)
    if not all(isfinite(v) for v in (x,y,z)):
        raise ValueError('Nonfinite mesh vertex')
    return Vec3(x,y,z)


def triangle_height(a,b,c,x,y):
    """Interpolate exact detail triangles, including overlapping floors."""
    u,v=b.x-a.x,b.y-a.y
    w,t=c.x-a.x,c.y-a.y
    det=u*t-v*w
    if abs(det)<1e-8:
        return None
    p=((x-a.x)*t-(y-a.y)*w)/det
    q=(u*(y-a.y)-v*(x-a.x))/det
    if min(p,q,1-p-q)<-1e-5:
        return None
    return a.z+p*(b.z-a.z)+q*(c.z-a.z)


WATER_FLAG=8  # AzerothCore MMAP polygon flag NAV_WATER


class MeshTile:
    def __init__(self,data):
        magic,version,format_version,size=unpack_from('<4sIII',data)
        if (magic,version,format_version)!=(b'PAMM',7,20) or len(data)-size!=56:
            raise ValueError('Unsupported realm MMAP tile format')
        if not 100<=size<=MAX_BYTES:
            raise ValueError('Invalid MMAP payload size')
        h=unpack_from('<15i10f',data,56)
        if h[:2]!=(0x444e4156,7):
            raise ValueError('Invalid Detour header')
        self.tile_id=h[2:5]
        self.poly_count,self.vert_count,links,details,dv,dt,bv,oc,base=h[6:15]
        counts=(self.poly_count,self.vert_count,links,details,dv,dt,bv,oc,base)
        if min(counts)<0 or details!=base or base+oc!=self.poly_count:
            raise ValueError('Invalid Detour section counts')
        if size!=100+12*self.vert_count+32*self.poly_count+16*links+12*details+12*dv+4*dt+16*bv+36*oc:
            raise ValueError('Unsupported or truncated Detour section layout')
        self.vertices=tuple(world_vertex(data,156+i*12) for i in range(self.vert_count))
        poly_offset=156+12*self.vert_count
        detail_offset=poly_offset+32*self.poly_count+16*links
        vertex_offset=detail_offset+12*details
        tri_offset=vertex_offset+12*dv
        self.detail_vertices=tuple(world_vertex(data,vertex_offset+i*12) for i in range(dv))
        self.cells=defaultdict(list)
        self.water=defaultdict(list)
        for i in range(details):
            poly=unpack_from('<I6H6HHBB',data,poly_offset+32*i)
            flags,n,area=poly[-3:]
            if not 3<=n<=6 or area>>6 or max(poly[1:1+n])>=self.vert_count:
                raise ValueError('Invalid ground polygon')
            vi,ti,nv,nt=unpack_from('<IIBBxx',data,detail_offset+12*i)
            if vi+nv>dv or ti+nt>dt:
                raise ValueError('Invalid polygon detail bounds')
            if not flags&(1|WATER_FLAG):
                continue  # Ground and water surfaces only.
            vertices=tuple(self.vertices[j] for j in poly[1:1+n])+self.detail_vertices[vi:vi+nv]
            for j in range(ti,ti+nt):
                indices=unpack_from('<3B',data,tri_offset+4*j)
                if max(indices)>=len(vertices):
                    raise ValueError('Invalid detail triangle index')
                triangle=tuple(vertices[k] for k in indices)
                if flags&1:
                    self.add_triangle(triangle)
                else:
                    # Do not assume water is walkable: it is kept apart, only
                    # to tell a point under a water surface from dry ground.
                    self.add_triangle(triangle,cells=self.water)

    def add_triangle(self,triangle,cells=None):
        xs=[v.x for v in triangle]
        ys=[v.y for v in triangle]
        lo,hi=floor(min(xs)/CELL),floor(max(xs)/CELL)
        left,right=floor(min(ys)/CELL),floor(max(ys)/CELL)
        if hi-lo>64 or right-left>64:
            raise ValueError('Invalid mesh triangle bounds')
        for i in range(lo,hi+1):
            for j in range(left,right+1):
                (self.cells if cells is None else cells)[i,j].append(triangle)

    def heights(self,x,y,*,cells=None):
        if not all(isfinite(v) for v in (x,y)):
            return ()
        triangles=(self.cells if cells is None else cells).get((floor(x/CELL),floor(y/CELL)),())
        heights=[]
        for a,b,c in triangles:
            z=triangle_height(a,b,c,x,y)
            if z is not None and not any(abs(z-h)<.01 for h in heights):
                heights.append(z)
        return tuple(sorted(heights))


class MeshAtlas:
    def __init__(self,archives):
        self.archives=tuple(Path(p) for p in archives)

    @lru_cache(maxsize=12)
    def tile(self,map_id,ix,iy):
        for path in self.archives:
            try:
                return MeshTile(read_member(path,
                    f'mmaps/{map_id:03d}{ix:02d}{iy:02d}.mmtile',MAX_BYTES))
            except (OSError,KeyError,ValueError,StructError,tarfile.TarError):
                continue
        return None

    def heights(self,map_id,x,y):
        coords=grid_coordinates(x,y)
        if coords is None:
            return None
        tile=self.tile(map_id,*coords[:2])
        return tile.heights(x,y) if tile is not None else None

    def water_heights(self,map_id,x,y):
        coords=grid_coordinates(x,y)
        if coords is None:
            return None
        tile=self.tile(map_id,*coords[:2])
        return tile.heights(x,y,cells=tile.water) if tile is not None else None


def under_water(atlas,map_id,point,*,depth=8.):
    """True when a water surface lies just above (or at) this point; None without coverage.

    The realm's MMAPs mark water polygons (flag 8) at the surface over the bed
    the ground mesh follows: in the Undercity canal the water is at -64.2 over
    a floor at -66.1, while the walkways beside it stand above the water.
    """
    if atlas is None or type(map_id) is not int:
        return None
    surfaces=atlas.water_heights(map_id,point.x,point.y)
    if surfaces is None:
        return None
    return any(point.z-.5<=z<=point.z+depth for z in surfaces)


@lru_cache(maxsize=1)
def default_mesh_atlas():
    root=geography_directory()
    if root is not None and (root/'mmaps').is_dir():
        return MeshAtlas([root])
    for parent in Path(__file__).resolve().parents:
        root=parent/'datadb'/'realm-source'
        archives=sorted(root.glob('*-geography.tar.gz'))
        if archives:
            return MeshAtlas(archives)
    return None


def surface_supported(atlas,map_id,point,*,tolerance=1.75):
    """True/False on covered tiles; None where coverage is absent."""
    if atlas is None or type(map_id) is not int:
        return None
    heights=atlas.heights(map_id,point.x,point.y)
    return None if heights is None else any(abs(z-point.z)<=tolerance for z in heights)


def narrow_firing_perch(atlas,map_id,point):
    """Flag a verified ground point with insufficient nearby same-floor mesh.

    This is advisory edge clearance, not collision or spell LOS evidence.
    Unknown coverage, including a missing adjacent tile, never implies danger.
    """
    if surface_supported(atlas,map_id,point) is not True:
        return False
    offsets=((1.25,0),(-1.25,0),(0,1.25),(0,-1.25))
    return any(surface_supported(atlas,map_id,Vec3(point.x+dx,point.y+dy,point.z))
               is False for dx,dy in offsets)


def firing_perch_risky(map_id,point):
    return narrow_firing_perch(default_mesh_atlas(),map_id,point)


def target_surface_penalty(map_id,point):
    """Prefer matched surfaces without excluding flying or scripted targets."""
    return surface_supported(default_mesh_atlas(),map_id,point) is False
