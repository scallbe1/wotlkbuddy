"""Read-only AzerothCore MAPS v9 outdoor terrain; not a collision or cave oracle.

Format reference: AzerothCore GridTerrainData.h/.cpp. Coordinate conversion
uses 64 grids of 1600/3 yards, 128 cells per grid. Heights are interpolated
from the four corner vertices and cell-center vertex of each terrain cell.
"""
from functools import lru_cache
from math import floor, hypot, ceil, isfinite
from pathlib import Path
from struct import unpack_from, calcsize, error as StructError
import tarfile
from wotlkbuddy.navigation.geography_source import geography_directory, read_member

GRID = 1600 / 3
MAX_TILE = 1_000_000
DARK_WATER = 0x10        # MAP_LIQUID_TYPE_DARK_WATER: fatigue


def grid_coordinates(x, y):
    if not all(isfinite(v) for v in (x, y)):
        return None
    gx, gy = 32-x/GRID, 32-y/GRID
    if not (0 <= gx < 64 and 0 <= gy < 64):
        return None
    ix, iy = floor(gx), floor(gy)
    return ix, iy, (gx-ix)*128, (gy-iy)*128


class TerrainTile:
    def __init__(self, data):
        self.data = data
        magic, version, build, ao, az, ho, hz, lo, lz, oo, oz = unpack_from('<4s10I', data)
        if (magic, version, build) != (b'MAPS', 9, 12340):
            raise ValueError('Unsupported realm terrain version')
        for offset, size in ((ao,az),(ho,hz),(lo,lz),(oo,oz)):
            if (offset or size) and (offset<44 or not size or offset+size>len(data)):
                raise ValueError('Invalid terrain section bounds')
        if hz<16:
            raise ValueError('Missing terrain height header')
        magic, flags, base, peak = unpack_from('<4sIff', data, ho)
        if magic!=b'MHGT' or flags&~15 or flags&6==6 or not all(isfinite(v) for v in (base,peak)) or peak<base:
            raise ValueError('Invalid terrain height encoding')
        self.flat=bool(flags&1)
        self.base=base
        self.fmt='H' if flags&2 else 'B' if flags&4 else 'f'
        self.scale=(peak-base)/(65535 if self.fmt=='H' else 255)
        self.width=calcsize(self.fmt)
        self.start=ho+16
        if not self.flat and hz<16+self.width*(129*129+128*128):
            raise ValueError('Truncated terrain vertices')
        if oo and oz!=512:
            raise ValueError('Unexpected terrain hole mask size')
        self.holes=oo
        self.liquid=lo if lz>=16 and data[lo:lo+4]==b'MLIQ' else 0
        self.area_offset=ao
        self.area_size=az

    def water(self, u, v):
        """(liquid flags of these 33 yards, the level of the surface); 0 where there is none."""
        if not self.liquid:
            return 0, 0.
        flags,kind,_,left,top,width,height,level=unpack_from('<2BH4Bf',self.data,self.liquid+4)
        at,i,j=self.liquid+16,floor(u),floor(v)
        try:
            if not flags&1:             # not the same in the whole tile
                kind=self.data[at+512+i//8*16+j//8]
                at+=768
            if not flags&2:
                inside=0<=i-top<height and 0<=j-left<width
                level=unpack_from('<f',self.data,at+4*((i-top)*width+j-left))[0] if inside else 0.
        except (IndexError,StructError):
            return 0, 0.
        return kind, level

    def vertex(self, index):
        raw=unpack_from('<'+self.fmt,self.data,self.start+self.width*index)[0]
        return raw if self.fmt=='f' else self.base+raw*self.scale

    def height(self, u, v):
        i,j=floor(u),floor(v)
        if not (0<=i<128 and 0<=j<128):
            return None
        if self.holes:
            mask=unpack_from('<H',self.data,self.holes+2*((i//8)*16+j//8))[0]
            if mask & (1<<((i%8//2)*4+j%8//2)):
                return None
        if self.flat:
            return self.base
        x,y=u-i,v-j
        idx=i*129+j
        # Barycentric weights of the center and the two corners of the
        # containing triangle; sum to one on either side of each diagonal.
        w=2*min(x,y,1-x,1-y)
        corner=self.vertex(idx if x+y<1 else idx+130)
        side=self.vertex(idx+129 if x>y else idx+1)
        center=self.vertex(129*129+i*128+j)
        value=w*center+abs(1-x-y)*corner+abs(x-y)*side
        return value if isfinite(value) else None


class TerrainAtlas:
    def __init__(self, archive):
        sources=archive if isinstance(archive,(list,tuple)) else [archive]
        self.archives=tuple(Path(source) for source in sources)
        self.archive=self.archives[0]

    @lru_cache(maxsize=32)
    def tile(self, map_id, ix, iy):
        """The first source that covers this tile; regional archives do not overlap."""
        for source in self.archives:
            try:
                return TerrainTile(read_member(source,
                    f'maps/{map_id:03d}{ix:02d}{iy:02d}.map',MAX_TILE))
            except (OSError, KeyError, ValueError, StructError, tarfile.TarError):
                continue
        return None

    def height(self, map_id, x, y):
        coords=grid_coordinates(x,y)
        if coords is None:
            return None
        ix,iy,u,v=coords
        tile=self.tile(map_id,ix,iy)
        return tile.height(u,v) if tile else None


    def water(self, map_id, x, y):
        coords=grid_coordinates(x,y)
        tile=self.tile(map_id,*coords[:2]) if coords else None
        return tile.water(*coords[2:]) if tile else (0,0.)

    def deep_ocean(self, map_id, x, y):
        return bool(self.water(map_id,x,y)[0]&DARK_WATER)

    def swims(self, map_id, x, y, z):
        """Water over his head here, and he is in it rather than on a pier above it."""
        kind,level=self.water(map_id,x,y)
        if not kind or z>level+1:
            return False
        ground=self.height(map_id,x,y)
        return ground is not None and ground<level-1.5


@lru_cache(maxsize=1)
def default_atlas():
    # The full-world geography folder (datadb/geography); without it the
    # validated navigation behaviour is unchanged.
    root=geography_directory()
    return TerrainAtlas(root) if root is not None and (root/'maps').is_dir() else None


def exposed_slope(atlas, map_id, start, end):
    """Outdoor slope hint, never a claim of visibility or walkability.

    Require both endpoints and intermediate route samples to agree with
    ground. Missing tiles, holes, bridges and underground routes are unknown.
    Risk means a steep grade along the path or a drop beside it.
    """
    if atlas is None:
        return False
    distance=hypot(end.x-start.x,end.y-start.y)
    if not .1<=distance<=30:
        return False
    n=max(1,ceil(distance/1.5))
    dx,dy=(end.x-start.x)/distance,(end.y-start.y)/distance
    previous=None
    risky=False
    for i in range(n+1):
        t=i/n
        x,y,z=start.x+t*(end.x-start.x),start.y+t*(end.y-start.y),start.z+t*(end.z-start.z)
        ground=atlas.height(map_id,x,y)
        if ground is None or abs(ground-z)>2.0:
            return False
        if previous is not None and abs(ground-previous)>.65*distance/n:
            risky=True
        for sign in (-1,1):
            side=atlas.height(map_id,x-sign*dy*1.5,y+sign*dx*1.5)
            if side is not None and ground-side>1.2:
                risky=True
        previous=ground
    return risky


def terrain_caution(world, waypoint):
    map_id=getattr(world,'map_id',None)
    if type(map_id) is not int or map_id<0:
        return False  # Never guess the map when terrain identity is unavailable.
    return exposed_slope(default_atlas(),map_id,world.position,waypoint)
