"""Validate native navigation geometry against the committed realm export."""
from pathlib import Path
import tarfile
import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_mesh import MeshTile,MeshAtlas,triangle_height


def test_triangle_height_and_outside():
    a,b,c=Vec3(0,0,1),Vec3(4,0,5),Vec3(0,4,1)
    assert triangle_height(a,b,c,1,1)==pytest.approx(2)
    assert triangle_height(a,b,c,4,4) is None
    assert triangle_height(a,b,b,1,1) is None


def test_actual_realm_mesh_layout_and_world_coordinates():
    root=Path(__file__).resolve().parents[1]/'datadb'/'realm-source'
    archives=tuple(root.glob('*-geography.tar.gz'))
    assert archives
    with tarfile.open(archives[0]) as tar:
        raw=tar.extractfile('mmaps/0002828.mmtile').read()
    tile=MeshTile(raw)
    assert tile.tile_id==(16,33,0)
    assert (tile.poly_count,tile.vert_count)==(3874,6423)
    heights=tile.heights(1843.35,1637.80)
    assert any(abs(h-96.93)<3 for h in heights)
    with pytest.raises(ValueError):
        MeshTile(raw[:-1])
    atlas=MeshAtlas(archives)
    assert atlas.heights(0,1843.35,1637.80)==heights
    assert atlas.heights(1,1843.35,1637.80) is None


def test_perch_uses_matching_floor_not_lower_overlapping_floor():
    from types import SimpleNamespace as NS
    from wotlkbuddy.navigation.realm_mesh import narrow_firing_perch,surface_supported
    point=Vec3(0,0,10)
    atlas=NS(heights=lambda mid,x,y:(0,10) if x<=0 else (0,))
    assert surface_supported(atlas,7,point) is True
    assert narrow_firing_perch(atlas,7,point)
    unknown=NS(heights=lambda mid,x,y:None if x>0 else (10,))
    assert not narrow_firing_perch(unknown,7,point)
    assert surface_supported(None,7,point) is None
    assert not narrow_firing_perch(atlas,7,Vec3(0,0,20))
