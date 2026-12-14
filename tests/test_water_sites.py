from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_mesh import MeshAtlas, under_water
from wotlkbuddy.questing import recovery_rest

MESH = Path('/home/claude/mesh/mmaps/0002931.mmtile')


def test_without_mesh_data_nothing_is_called_water():
    assert under_water(None, 0, Vec3(0, 0, 0)) is None


@pytest.mark.skipif(not MESH.exists(), reason='realm MMAP tiles not on this machine')
def test_the_undercity_canal_is_water_and_its_walkways_are_not():
    atlas = MeshAtlas([MESH.parents[1]])
    assert under_water(atlas, 0, Vec3(1436.2, 273.35, -66.31)) is True
    assert under_water(atlas, 0, Vec3(1430.8, 303.6, -62.2)) is False
    assert under_water(atlas, 0, Vec3(1413.8, 361.2, -66.0)) is False


def test_he_swims_to_the_nearest_dry_ground(monkeypatch):
    import wotlkbuddy.questing.resurrection_site as site
    monkeypatch.setattr(site, 'water_check', lambda m: (lambda p: p.x < 5))
    nav = NS(nearest_point=lambda m, p: p, find_path=lambda m, a, b: [a, b])
    where = NS(map_id=0, position=Vec3(0, 0, 0))
    path = recovery_rest.land_route(nav, where)
    assert path[-1].x >= 5 and path[-1].distance_to(where.position) <= 12.5
