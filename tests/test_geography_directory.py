from pathlib import Path
import tarfile

from wotlkbuddy.navigation import realm_terrain, realm_mesh, realm_vmap
from wotlkbuddy.navigation.geography_source import read_member
from test_realm_terrain import tile_data
import pytest


def test_local_terrain_and_mesh_use_native_names(tmp_path, monkeypatch):
    (tmp_path/'maps').mkdir()
    (tmp_path/'mmaps').mkdir()
    (tmp_path/'vmaps').mkdir()
    (tmp_path/'maps/0002035.map').write_bytes(tile_data(1))
    archive=Path(__file__).resolve().parents[1]/'datadb/realm-source/deathknell-geography.tar.gz'
    with tarfile.open(archive) as tar:
        data=tar.extractfile('mmaps/0002828.mmtile').read()
    (tmp_path/'mmaps/0002828.mmtile').write_bytes(data)
    monkeypatch.setenv('WOTLKBUDDY_GEOGRAPHY_ROOT',str(tmp_path))
    monkeypatch.setenv('WOTLKBUDDY_STATIC_COLLISION','1')
    monkeypatch.delenv('WOTLKBUDDY_COLLISION_ARCHIVE',raising=False)
    for factory in (realm_terrain.default_atlas,realm_mesh.default_mesh_atlas,realm_vmap.default_vmap_atlas):
        factory.cache_clear()
    try:
        terrain=realm_terrain.default_atlas()
        mesh=realm_mesh.default_mesh_atlas()
        collision=realm_vmap.default_vmap_atlas()
        assert terrain.tile(0,20,35).height(1,1)==10
        assert terrain.tile(0,35,20) is None
        assert mesh.tile(0,28,28).tile_id==(16,33,0)
        assert mesh.tile(1,28,28) is None
        assert collision.source==tmp_path
        (tmp_path/'vmaps/house.m2').write_bytes(b'model')
        assert collision.read('house.m2.vmo')==b'model'
        with pytest.raises(ValueError):
            read_member(tmp_path,'vmaps/house.m2',2)
    finally:
        for factory in (realm_terrain.default_atlas,realm_mesh.default_mesh_atlas,realm_vmap.default_vmap_atlas):
            factory.cache_clear()


def test_legacy_collision_override_accepts_directory(tmp_path,monkeypatch):
    (tmp_path/'vmaps').mkdir()
    monkeypatch.setenv('WOTLKBUDDY_STATIC_COLLISION','1')
    monkeypatch.setenv('WOTLKBUDDY_COLLISION_ARCHIVE',str(tmp_path))
    realm_vmap.default_vmap_atlas.cache_clear()
    try:
        assert realm_vmap.default_vmap_atlas().source==tmp_path
    finally:
        realm_vmap.default_vmap_atlas.cache_clear()
