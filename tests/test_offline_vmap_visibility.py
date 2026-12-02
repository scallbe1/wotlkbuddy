from struct import pack
from pathlib import Path
import tarfile

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_vmap import (
    MAGIC, MID, GeometryUnavailable, Spawn, CollisionMesh, VmapAtlas,
    read_tile, read_model, tree_count, world_vertex)
from wotlkbuddy.navigation.firing_access import (
    find_firing_access, static_firing_clear, walk_edge)


def bih(n):
    return pack('<6fI',0,0,0,1,1,1,0)+pack('<I',n)+pack('<'+'I'*n,*range(n))


def model(vertices,indices):
    return (MAGIC+b'WMOD'+pack('<II',8,0)+b'GMOD'+pack('<I',1)
            +bytes(32)+b'VERT'+pack('<II',4+12*len(vertices),len(vertices))
            +b''.join(pack('<3f',*p) for p in vertices)
            +b'TRIM'+pack('<II',4+12*len(indices),len(indices))
            +b''.join(pack('<3I',*tri) for tri in indices)
            +b'MBIH'+bih(len(indices))+b'LIQU'+pack('<I',0)
            +b'GBIH'+bih(1))


def placement(name=b'house'):
    return (MAGIC+pack('<I',1)+pack('<IHI7f',4,0,1,MID,MID,0,0,0,0,1)
            +bytes(24)+pack('<I',len(name))+name+pack('<I',0))


def wall(a,b,height=4):
    c,d=Vec3(a.x,a.y,height),Vec3(b.x,b.y,height)
    return ((a,b,c),(b,d,c))


def house():
    return CollisionMesh(
        wall(Vec3(-8,-8,0),Vec3(8,-8,0))
        +wall(Vec3(-8,8,0),Vec3(8,8,0))
        +wall(Vec3(-8,-8,0),Vec3(-8,8,0))
        +wall(Vec3(8,-8,0),Vec3(8,-2,0))
        +wall(Vec3(8,2,0),Vec3(8,8,0)))


class Flat:
    def heights(self,map_id,x,y):
        return (0.,)


class Static:
    def __init__(self,mesh):
        self.mesh=mesh

    def clear(self,map_id,a,b):
        return self.mesh.hit(a,b) is None


def test_binary_parser_and_real_transform(tmp_path):
    root=tmp_path/'vmaps'
    root.mkdir()
    (root/'000.vmtree').write_bytes(MAGIC+b'\x01NODE'+bih(1)+b'GOBJ')
    # Internal coordinates are reflected in X/Y into world space.
    (root/'000_31_31.vmtile').write_bytes(placement())
    data=model([(0,-4,0),(0,4,0),(0,-4,4),(0,4,4)],[(0,1,2),(1,3,2)])
    (root/'house.vmo').write_bytes(data)
    assert tree_count((root/'000.vmtree').read_bytes())==1
    assert len(read_tile(placement(),1))==1
    assert len(read_model(data))==2
    atlas=VmapAtlas(tmp_path)
    tile=atlas.tile(0,31,31)
    assert tile.hit(Vec3(-3,0,2),Vec3(3,0,2))==pytest.approx(.5)
    assert tile.hit(Vec3(-3,6,2),Vec3(3,6,2)) is None
    assert tile.hit(Vec3(-3,0,2),Vec3(0,0,2))==pytest.approx(1.)
    assert atlas.clear(0,Vec3(1,1,2),Vec3(3,1,2)) is True
    assert atlas.clear(0,Vec3(1,6,2),Vec3(-3,6,2)) is None


def test_model_rotation_scale_translation():
    spawn=Spawn(4,1,(MID-10,MID-20,3),(0,90,0),2,'house')
    point=world_vertex((1,0,0),spawn)
    assert point.x==pytest.approx(10)
    assert point.y==pytest.approx(18)
    assert point.z==pytest.approx(3)


def test_invalid_and_missing_geometry_never_becomes_clear(tmp_path):
    with pytest.raises(GeometryUnavailable):
        read_tile(placement(b'../house'))
    with pytest.raises(GeometryUnavailable):
        read_tile(placement()[:-1])
    with pytest.raises(GeometryUnavailable):
        read_model(MAGIC+b'WMOD'+pack('<II',8,0)+b'GMOD'+pack('<I',1))
    assert VmapAtlas(tmp_path).clear(0,Vec3(1,1,0),Vec3(2,2,0)) is None


def test_shortest_firing_access_goes_around_house_to_opening():
    mesh,collision=Flat(),Static(house())
    start,target=Vec3(0,-16,0),Vec3(0,0,0)
    assert static_firing_clear(collision,0,start,target) is False
    route=find_firing_access(mesh,collision,0,start,target,radius=42)
    assert route.status=='candidate'
    assert route.path[0]==start
    assert route.path[-1].x>8
    assert abs(route.path[-1].y)<6
    assert static_firing_clear(collision,0,route.path[-1],target)
    assert all(walk_edge(mesh,collision,0,a,b) for a,b in zip(route.path,route.path[1:]))


def test_unknown_collision_prevents_offline_route():
    class Unknown:
        def clear(self,*args):
            return None
    result=find_firing_access(Flat(),Unknown(),0,Vec3(0,-16,0),Vec3(0,0,0))
    assert result.status=='incomplete_geometry'
    assert not result.path


def test_repository_export_does_not_claim_unavailable_collision():
    archive=Path(__file__).resolve().parents[1]/'datadb/realm-source/deathknell-geography.tar.gz'
    if not archive.is_file():
        pytest.skip('historical archive not checked out')
    atlas=VmapAtlas(archive)
    with tarfile.open(archive,'r:gz') as tar:
        names=tar.getnames()
    if not any(n.startswith('vmaps/') for n in names):
        assert atlas.clear(0,Vec3(2760,770,116),Vec3(2767,782,119)) is None
