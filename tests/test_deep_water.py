"""Live 20270101-220130: across the deep ocean to the mage trainer of Sen'jin, dead of fatigue, and again beside his body."""
from struct import pack
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import deep_water
from wotlkbuddy.navigation.realm_terrain import DARK_WATER, TerrainTile

RATCHET, SENJIN, OUT_THERE = Vec3(-1270, -3900, -2), Vec3(-1270, -4900, -2), Vec3(-1270, -4430, -1.5)


@pytest.fixture
def sea(monkeypatch):
    """Deep from y -4160 to -4460, for x below -1200; water everywhere."""
    dark = lambda m, x, y: x < -1200 and -4460 < y < -4160
    monkeypatch.setattr(deep_water, 'default_atlas', lambda: NS(deep_ocean=dark, swims=lambda m, x, y, z: z < 0))


def straight(a, b):
    return [a, b]


def go(a, b, path=None):
    return deep_water.kept_out(straight, lambda p: p, 1, a, b, path or [a, b])


def test_he_goes_round_it(sea):
    assert deep_water.longest(1, [RATCHET, SENJIN]) == pytest.approx(300, abs=10)
    way = go(RATCHET, SENJIN)
    assert way[0] == RATCHET and way[-1] == SENJIN and len(way) > 2
    assert deep_water.longest(1, way) <= deep_water.MOST_YARDS
    assert sum(a.distance_to(b) for a, b in zip(way, way[1:])) < 1100


def test_no_way_ends_out_there_and_none_is_better_than_that_one(sea, monkeypatch):
    assert go(RATCHET, OUT_THERE) == []
    monkeypatch.setattr(deep_water, 'default_atlas', lambda: NS(deep_ocean=lambda m, x, y: -4460 < y < -4160))
    assert go(RATCHET, SENJIN) == []


def test_a_short_piece_of_it_is_no_danger_and_a_ghost_goes_to_his_body(sea):
    corner = [Vec3(-1260, -4100, -2), Vec3(-1180, -4230, -2)]
    assert 0 < deep_water.longest(1, corner) < 100 and go(*corner) == corner
    with deep_water.as_ghost():
        assert go(RATCHET, OUT_THERE) == [RATCHET, OUT_THERE]
        with deep_water.as_ghost(False):
            assert go(RATCHET, OUT_THERE) == []


def test_up_again_he_swims_straight_out_of_it(sea, monkeypatch):
    from wotlkbuddy.questing import recovery_rest
    out = deep_water.way_out(1, OUT_THERE)
    assert out.distance_to(OUT_THERE) < 50 and not deep_water.deep(1, out)
    assert deep_water.way_out(1, RATCHET) is None
    swum, said = [], []
    monkeypatch.setattr(recovery_rest, 'follow_world_path', lambda path, **k: swum.append(path[-1]))
    driver = NS(keyboard=None, emergency_stop_requested=lambda: False)
    assert recovery_rest.leave_deep_water(NS(map_id=1, position=OUT_THERE), sample=None, driver=driver, log=said.append)
    assert swum == [out] and 'deep ocean' in said[0]
    assert not recovery_rest.leave_deep_water(NS(map_id=1, position=RATCHET), sample=None, driver=driver, log=said.append)


def test_the_place_to_get_up_at_is_not_out_there(sea):
    from wotlkbuddy.questing.resurrection_site import water_check
    assert water_check(1)(OUT_THERE) and not deep_water.deep(1, Vec3(-1270, -4430, 20))        # on a bridge or a ship


def test_the_water_of_the_realms_terrain_files():
    kinds = bytearray(256)
    kinds[3*16+5] = DARK_WATER | 2
    liquid = pack('<4s2BH4Bf', b'MLIQ', 0, 2, 0, 0, 0, 128, 128, -500.)+bytes(512)+bytes(kinds)+pack('<f', 1.5)*(128*128)
    head = 44
    height = pack('<4sIff', b'MHGT', 1, -30., -30.)
    data = pack('<4s10I', b'MAPS', 9, 12340, 0, 0, head, len(height), head+len(height), len(liquid), 0, 0)+height+liquid
    tile = TerrainTile(data)
    assert tile.water(3*8+1, 5*8+7) == (DARK_WATER | 2, 1.5) and tile.water(0, 0) == (0, 1.5)
