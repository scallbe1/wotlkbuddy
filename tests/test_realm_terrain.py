"""Test the realm terrain decoder against synthetic and uploaded tiles."""
from struct import pack
from types import SimpleNamespace

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_terrain import (
    TerrainTile, grid_coordinates, exposed_slope,
)


def tile_data(flags, vertices=b'', holes=b''):
    height=pack('<4sIff',b'MHGT',flags,10.,20.)+vertices
    return pack('<4s10I',b'MAPS',9,12340,0,0,44,len(height),0,0,
                44+len(height) if holes else 0,len(holes))+height+holes


def test_flat_and_unsupported_format():
    tile=TerrainTile(tile_data(1))
    assert tile.height(4.5,7.5)==10
    assert tile.height(128,4) is None
    with pytest.raises(ValueError, match='version'):
        TerrainTile(b'NOPE'+tile_data(1)[4:])


def test_quantized_center_and_corners():
    corner=bytearray(129*129)
    corner[129]=255
    corner[1]=255
    center=bytearray([128])*(128*128)
    tile=TerrainTile(tile_data(4,corner+center))
    assert tile.height(0,0)==10
    assert tile.height(.5,.5)==pytest.approx(10+128*10/255)
    assert tile.height(.5,0)==15
    assert tile.height(0,.5)==15


def test_terrain_holes_are_unknown():
    holes=pack('<H',1)+bytes(510)
    tile=TerrainTile(tile_data(1,holes=holes))
    assert tile.height(.5,.5) is None
    assert tile.height(2.5,.5)==10


def fixture_atlas():
    # One real realm tile (Deathknell, 28/28) kept as a test fixture.
    from pathlib import Path
    from wotlkbuddy.navigation.realm_terrain import TerrainAtlas
    return TerrainAtlas(Path(__file__).resolve().parent/'fixtures/geography')


def test_real_realm_tiles_and_coordinates():
    atlas=fixture_atlas()
    assert atlas is not None
    assert grid_coordinates(1989.49,1664.32)[:2]==(28,28)
    assert atlas.height(0,1989.49,1664.32)==pytest.approx(76.08,abs=.03)
    assert atlas.height(0,2034.43,1800.33)==pytest.approx(111.07,abs=.05)
    assert atlas.height(1,1989.49,1664.32) is None


def test_real_realm_ledge_approach_uses_caution():
    atlas=fixture_atlas()
    assert exposed_slope(atlas,0,Vec3(2034.43,1800.33,111.07),
                         Vec3(2037.04,1796.15,106.83))
    # Never infer walkability from outdoor terrain when on another floor.
    assert not exposed_slope(atlas,0,Vec3(2034.43,1800.33,90),
                             Vec3(2037.04,1796.15,90))


def test_surface_hint_requires_agreement_and_complete_coverage():
    slope=SimpleNamespace(height=lambda map_id,x,y:10-x)
    flat=SimpleNamespace(height=lambda map_id,x,y:10.)
    partial=SimpleNamespace(height=lambda map_id,x,y:10. if x<1 else None)
    assert exposed_slope(slope,0,Vec3(0,0,10),Vec3(4,0,6))
    assert not exposed_slope(flat,0,Vec3(0,0,10),Vec3(4,0,10))
    assert not exposed_slope(partial,0,Vec3(0,0,10),Vec3(4,0,10))
    assert not exposed_slope(None,0,Vec3(0,0,10),Vec3(4,0,6))


@pytest.mark.parametrize('identity', [{}, {'map_id':None}, {'map_id':-1}, {'map_id':'0'}])
def test_missing_or_invalid_map_identity_never_guesses_terrain(identity, monkeypatch):
    from wotlkbuddy.navigation import realm_terrain
    def unexpected_atlas():
        pytest.fail('Terrain must not be queried without a valid map ID')
    monkeypatch.setattr(realm_terrain,'default_atlas',unexpected_atlas)
    world=SimpleNamespace(position=Vec3(2034.43,1800.33,111.07),**identity)
    assert not realm_terrain.terrain_caution(world,Vec3(2037.04,1796.15,106.83))
