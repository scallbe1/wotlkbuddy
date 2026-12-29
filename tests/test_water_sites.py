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


def test_beach_away_from_mobs_even_if_nearest_bank_is_occupied(monkeypatch):
    import wotlkbuddy.questing.resurrection_site as site
    from wotlkbuddy.navigation import realm_mesh
    monkeypatch.setattr(realm_mesh, 'default_mesh_atlas', lambda: None)
    monkeypatch.setattr(site, 'water_check', lambda m: lambda p: -13 < p.x < 4)
    nav = NS(nearest_point=lambda m,p:p, find_path=lambda m,a,b:[a,b])
    where = NS(map_id=0, position=Vec3(0,0,0))
    path = recovery_rest.land_route(nav, where, (Vec3(17,0,0),))
    assert path[-1].x < -13


def test_clear_landing_does_not_excuse_swimming_through_an_enemy():
    from wotlkbuddy.questing.shore import safe_crossing
    enemy = Vec3(35,0,0)
    assert not safe_crossing((Vec3(0,0,0),Vec3(70,0,0)), (enemy,))


def test_search_beyond_old_limit_with_verified_segments(monkeypatch):
    import wotlkbuddy.questing.resurrection_site as site
    from wotlkbuddy.navigation import realm_mesh
    monkeypatch.setattr(realm_mesh, 'default_mesh_atlas', lambda: None)
    monkeypatch.setattr(site, 'water_check', lambda m: lambda p: p.x < 50)
    nav = NS(nearest_point=lambda m,p:p, find_path=lambda *args:[], segment_clear=lambda *args:True)
    where = NS(map_id=0, position=Vec3(0,0,0))
    assert recovery_rest.land_route(nav,where)[-1].x >= 50
    nav.segment_clear = lambda *args:False
    assert recovery_rest.land_route(nav,where) is None


def test_ghost_drift_into_water_blocks_retrieve(monkeypatch):
    from unittest.mock import Mock
    from wotlkbuddy.questing import death_recovery, resurrection_site
    from wotlkbuddy.live.control import LiveControlError
    driver = Mock()
    monkeypatch.setattr(resurrection_site, 'water_check', lambda m: lambda p: True)
    with pytest.raises(LiveControlError, match='water'):
        death_recovery.retrieve_on_land(NS(swimming=False), NS(position=Vec3(0,0,0)), 0, driver, lambda:None)
    driver.chat.assert_not_called()


def test_a_bank_is_free_when_nobody_there_would_notice_him(monkeypatch):
    """Live 20261229-220038: 'no safe shore within 96 yards', with a bank 14 yards off."""
    import wotlkbuddy.questing.resurrection_site as site
    from wotlkbuddy.navigation import realm_mesh
    monkeypatch.setattr(realm_mesh, 'default_mesh_atlas', lambda: None)
    monkeypatch.setattr(site, 'water_check', lambda m: lambda p: not 12 < p.x < 25)
    nav = NS(nearest_point=lambda m, p: p, find_path=lambda m, a, b: [a, b])
    where = NS(map_id=1, position=Vec3(0, 0, 0))
    around = lambda reach: tuple(site.Hazard(x, y, 0., reach) for x, y in ((40, 0), (40, 25), (40, -25)))
    assert recovery_rest.land_route(nav, where, around(18.)) is not None
    assert recovery_rest.land_route(nav, where, around(30.)) is None


def test_no_potion_is_held_for_a_bandage_he_cannot_use(monkeypatch):
    from wotlkbuddy.combat import mage_tactics as mt
    monkeypatch.setattr(mt, 'bandage_slot', lambda s: (0, 1))
    monkeypatch.setattr(mt, 'only_one_on_him', lambda *a: True)
    monkeypatch.setattr(mt, 'nova_ready', lambda *a: 8)
    state = lambda swimming: NS(swimming=swimming, player=NS(target_guid='e'), target_auras=())
    assert mt.bandage_instead(state(False), NS(), print)
    assert not mt.bandage_instead(state(True), NS(), print)
    assert not mt.bandage_instead(state(False), NS(root_did_not_hold=frozenset('e')), print)
