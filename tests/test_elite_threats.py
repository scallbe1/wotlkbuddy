"""One elite model for every check: each elite's own range, no fixed buffers."""
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import patrol_path_clear, route_patrols, static_patrols
from wotlkbuddy.questing.elite_threats import gap, static_zones


def test_no_fixed_patrol_buffers_remain_in_the_code():
    src = Path(__file__).parents[1]/'src'/'wotlkbuddy'
    text = '\n'.join(p.read_text(encoding='utf-8') for p in src.rglob('*.py'))
    for name in ('PATROL_CLEARANCE', 'EVACUATION_CLEARANCE', 'STATIONARY_CLEARANCE'):
        assert name not in text, name


def test_silverpine_son_of_arugal_by_his_real_range_and_friendlies_left_out():
    zones = static_zones(0, 19, 'Scourge')
    son = [z for z in zones if z.name == 'Son of Arugal']
    assert son and {round(z.radius) for z in son} == {32, 42}     # loop, and wanderers (+10)
    # No friendly elites (Deathguards, Undercity) and no phased spawns near Undercity.
    assert not [z for z in zones if 1500 < z.x < 2600 and -1000 < z.y < 1000]


def test_a_route_83_yards_from_the_loop_is_clear_and_one_through_it_is_not():
    driver = NS(player_level=19, player_race='Scourge')
    zones = route_patrols(driver, 0)
    assert static_patrols(driver, 0)
    near_spiders = Vec3(1171.1, 1884.8, 20.6)       # where the 90-yard zone evacuated him
    assert gap(near_spiders, zones) > 0
    assert patrol_path_clear((near_spiders, Vec3(1160, 1950, 15)), zones)
    assert not patrol_path_clear((Vec3(1190, 1760, 15), Vec3(1260, 1880, 10)), zones)
