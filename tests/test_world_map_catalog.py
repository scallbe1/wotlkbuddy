"""Zone sizes and town continents come from the realm DBC, not from code."""
import pytest

from wotlkbuddy.live.world_map_catalog import town_map, world_map_catalog, zone_span
from wotlkbuddy.questing import hearth
from wotlkbuddy.questing.realm_patrols import ALWAYS_AVOID

# The hand-written table this catalog replaced: (map, width, height) per map token.
PREVIOUS_TABLE = {
    'Alterac': (0, 2799.999, 1866.674),
    'Arathi': (0, 3600.0, 2400.009),
    'Ashenvale': (1, 5766.729, 3843.722),
    'Aszhara': (1, 5070.887, 3381.226),
    'AzuremystIsle': (530, 4070.877, 2714.564),
    'Badlands': (0, 2487.501, 1658.34),
    'Barrens': (1, 10133.442, 6756.202),
    'BladesEdgeMountains': (530, 5424.971, 3616.554),
    'BlastedLands': (0, 3349.999, 2233.342),
    'BloodmystIsle': (530, 3262.536, 2174.984),
    'BoreanTundra': (571, 5764.582, 3843.765),
    'BurningSteppes': (0, 2929.167, 1952.091),
    'CrystalsongForest': (571, 2722.917, 1814.59),
    'Dalaran': (571, 830.015, 553.342),
    'Darkshore': (1, 6550.071, 4366.635),
    'Darnassis': (1, 1058.344, 705.724),
    'DeadwindPass': (0, 2499.999, 1666.674),
    'Desolace': (1, 4495.883, 2997.895),
    'Dragonblight': (571, 5608.332, 3739.598),
    'DunMorogh': (0, 4925.001, 3283.346),
    'Durotar': (1, 5287.556, 3524.975),
    'Duskwood': (0, 2699.999, 1800.007),
    'Dustwallow': (1, 5250.057, 3499.975),
    'EasternPlaguelands': (0, 4031.249, 2687.51),
    'Elwynn': (0, 3470.833, 2314.592),
    'EversongWoods': (530, 4925.003, 3283.346),
    'Felwood': (1, 5750.063, 3833.306),
    'Feralas': (1, 6950.075, 4633.3),
    'Ghostlands': (530, 3300.002, 2200.009),
    'GrizzlyHills': (571, 5249.999, 3500.014),
    'Hellfire': (530, 5164.556, 3443.642),
    'Hilsbrad': (0, 3199.999, 2133.342),
    'Hinterlands': (0, 3849.999, 2566.677),
    'HowlingFjord': (571, 6045.832, 4031.265),
    'HrothgarsLanding': (571, 3677.083, 2452.094),
    'IcecrownGlacier': (571, 6270.833, 4181.267),
    'Ironforge': (0, 790.625, 527.607),
    'LakeWintergrasp': (571, 2974.999, 1983.341),
    'LochModan': (0, 2758.333, 1839.589),
    'Moonglade': (1, 2308.36, 1539.572),
    'Mulgore': (1, 5137.556, 3424.976),
    'Nagrand': (530, 5524.971, 3683.218),
    'Netherstorm': (530, 5574.971, 3716.551),
    'Ogrimmar': (1, 1402.619, 935.41),
    'Redridge': (0, 2170.833, 1447.922),
    'SearingGorge': (0, 2231.25, 1487.505),
    'ShadowmoonValley': (530, 5499.971, 3666.552),
    'ShattrathCity': (530, 1306.243, 870.806),
    'SholazarBasin': (571, 4356.25, 2904.178),
    'Silithus': (1, 3483.372, 2322.901),
    'SilvermoonCity': (530, 1211.459, 806.774),
    'Silverpine': (0, 4199.999, 2800.011),
    'StonetalonMountains': (1, 4883.386, 3256.227),
    'Stormwind': (0, 1737.501, 1158.338),
    'Stranglethorn': (0, 6381.248, 4254.183),
    'Sunwell': (530, 3327.081, 2218.758),
    'SwampOfSorrows': (0, 2293.751, 1529.174),
    'Tanaris': (1, 6900.075, 4599.967),
    'Teldrassil': (1, 5091.72, 3393.726),
    'TerokkarForest': (530, 5399.972, 3599.888),
    'TheExodar': (530, 1056.783, 704.683),
    'TheStormPeaks': (571, 7112.498, 4741.685),
    'ThousandNeedles': (1, 4400.047, 2933.312),
    'ThunderBluff': (1, 1043.761, 695.829),
    'Tirisfal': (0, 4518.748, 3012.512),
    'Undercity': (0, 959.375, 640.107),
    'UngoroCrater': (1, 3700.04, 2466.649),
    'WesternPlaguelands': (0, 4300.0, 2866.678),
    'Westfall': (0, 3500.0, 2333.343),
    'Wetlands': (0, 4135.416, 2756.261),
    'Winterspring': (1, 7100.077, 4733.299),
    'Zangarmarsh': (530, 5027.057, 3351.979),
    'ZulDrak': (571, 4993.749, 3329.18),
}


def test_dbc_archive_is_available():
    assert world_map_catalog() is not None


@pytest.mark.parametrize('token', sorted(PREVIOUS_TABLE))
def test_zone_spans_match_previous_table_within_a_fraction_of_a_yard(token):
    map_id, width, height = PREVIOUS_TABLE[token]
    span = zone_span(token)
    assert span is not None and span.map_id == map_id
    assert span.width == pytest.approx(width, abs=0.15)
    assert span.height == pytest.approx(height, abs=0.15)


def test_unknown_or_custom_maps_have_no_span():
    assert zone_span('DeathknellStart') is None
    assert zone_span('') is None


@pytest.mark.parametrize('town,map_id', [
    ('Brill', 0), ("Gallows' End Tavern", 0), ('Undercity', 0), ('Tarren Mill', 0),
    ("Grom'gol Base Camp", 0), ('The Sepulcher', 0), ('Orgrimmar', 1),
    ('Razor Hill', 1), ('Thunder Bluff', 1), ('Gadgetzan', 1),
    ('Goldshire', 0), ('Dolanaar', 1), ('Azure Watch', 530), ('Valgarde', 571)])
def test_bind_towns_resolve_to_their_continent_for_either_faction(town, map_id):
    assert town_map(town) == map_id


def test_unknown_bind_town_is_never_guessed():
    assert town_map('Nowhere In Particular') is None


def test_observed_inn_bind_name_comes_from_the_innkeeper_data_file():
    assert hearth._expected_bind_name(5688) == "gallows' end tavern"
    assert hearth._expected_bind_name(2388) is None


def test_always_avoid_policy_is_data():
    assert 2529 in ALWAYS_AVOID
