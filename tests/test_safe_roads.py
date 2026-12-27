"""The Sepulcher road to Tarren Mill, and routes priced by what is on them.

Live 20261223-172959: from the Undercity he walked and swam to the Vile Fin
island in Lordamere Lake and trod water there at full health.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.world_travel import validate_nav_path
from wotlkbuddy.navigation import roads
from wotlkbuddy.navigation.crowd_model import Crowd
from wotlkbuddy.navigation.proxy import NavigationProxy
from wotlkbuddy.navigation.route_planner import samples
from wotlkbuddy.navigation.taxi_network import TaxiEdge, TaxiNetwork, TaxiNode
from wotlkbuddy.questing import flight_travel as ft
from wotlkbuddy.questing import recovery_rest as rr

SEPULCHER, UNDERCITY = Vec3(473.94, 1533.95, 131.96), Vec3(1767.65, 67.12, -46.32)
LYDON = Vec3(-6.6, -899.44, 57.63)
MAGE = NS(player=NS(level=21, guid='me'), resources=NS(money_copper=90000, race_token='Scourge'))


class StraightProxy(NavigationProxy):
    """The real client; its worker answers with straight lines."""

    def __init__(self):
        self.asked = []

    def _request(self, data, **_):
        self.asked.append(data)
        return [data['start'], data['end']]


def test_the_road_is_walkable_and_he_beats_everything_beside_it():
    road, = roads.roads(0)
    assert len(validate_nav_path(road, road[0], road[-1], max_step=18.)) < 512
    crowd = Crowd(0, 21, 'Scourge')
    assert not crowd.blocked([p for p, _ in samples(road)])


def test_a_trip_between_the_towns_follows_the_road_from_wherever_he_joins_it():
    nav, (road,) = StraightProxy(), roads.roads(0)
    whole = nav.find_path(0, SEPULCHER, LYDON)
    assert whole[0].distance_to(SEPULCHER) < 3 and whole[-1].distance_to(LYDON) < 3
    assert set(road[2:-1]) <= set(whole)
    # Again after a death half way: on from there, never back to the start.
    half = nav.find_path(0, Vec3(-545, 533, 81), LYDON)
    assert 0 < len(half) < len(whole) and roads.yards(half) < .7*roads.yards(whole)
    back = nav.find_path(0, LYDON, SEPULCHER)
    assert abs(roads.yards(back)-roads.yards(whole)) < 60


def test_other_trips_are_left_to_the_navmesh():
    nav = StraightProxy()
    for a, b in ((UNDERCITY, LYDON), (SEPULCHER, UNDERCITY), (SEPULCHER, Vec3(550, 1500, 120))):
        assert nav.find_path(0, a, b) == [a, b]
    assert nav.find_path(1, SEPULCHER, LYDON) == [SEPULCHER, LYDON]


def test_he_flies_to_the_road_instead_of_walking_through_a_camp():
    a, b = TaxiNode(10, 0, SEPULCHER, 'Sepulcher', (1, 0)), TaxiNode(11, 0, Vec3(1567, 266, -43), 'Undercity', (1, 0))
    network = TaxiNetwork({10: a, 11: b}, (TaxiEdge(1, 11, 10, 110, 1700.),))
    driver = NS(flight_memo={'catalog': (network, {}), 'db': object(), 'known': {10, 11}})
    camp = Vec3(1235, 380, 31.5)    # the Vile Fins on the island

    class Nav(StraightProxy):
        def _request(self, data, **_):
            if data['start'][0] == UNDERCITY.x and data['end'][1] == LYDON.y:
                return [data['start'], (camp.x, camp.y, camp.z), data['end']]
            return super()._request(data)

    logs = []
    choice = ft.plan_flight(MAGE, NS(map_id=0, position=UNDERCITY), LYDON, driver=driver, nav=Nav(), log=logs.append)
    assert choice is not None and choice.destination_id == 10, logs


def water(health, monkeypatch, shore=None):
    monkeypatch.setattr(rr, 'swim_to_land', shore or (lambda *a, **k: False))
    state = NS(player=NS(guid='me', dead=False, in_combat=False, health=health, max_health=382),
               resources=NS(mana=1305, max_mana=1305), truncated=False, swimming=True)
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    where = NS(map_id=0, position=camp_shore)
    return rr.recover_and_buff(initial=state, sample=lambda: (state, where), driver=driver, nav=None,
                               read_hazards=lambda *_: (), sleep=lambda s: None) is state


camp_shore = Vec3(1238, 370, 31.5)


def test_full_health_in_the_water_does_not_look_for_a_shore(monkeypatch):
    def unexpected(*_, **__):
        raise AssertionError('nothing to rest for')
    assert water(382, monkeypatch, unexpected)


def test_with_no_safe_shore_he_swims_on_instead_of_floating(monkeypatch):
    assert water(150, monkeypatch)


def test_he_stays_on_the_road_to_its_end():
    """Live 20261223-182326: he left it 800 yards short and cut across Hillsbrad."""
    nav, (road,) = StraightProxy(), roads.roads(0)
    crowd = Crowd(0, 21, 'Scourge')
    for at in range(len(road)):
        if road[at].distance_to(LYDON) <= 100:
            break
        path = nav.find_path(0, road[at], LYDON)
        assert set(road[at+2:-1]) <= set(path), at
        assert not crowd.blocked([p for p, _ in samples(path)]), at
    # Pushed off it by a fight (his real position), he goes back to it.
    assert len(nav.find_path(0, Vec3(-304.19, -544.89, 57.26), LYDON)) > 20


def test_a_trip_between_two_places_beside_the_road_uses_that_stretch():
    """The operator: roads are quick and safe, always use one when there is one."""
    nav, (road,) = StraightProxy(), roads.roads(0)
    on, off = 120, 200
    path = nav.find_path(0, road[on], road[off])
    assert set(road[on+2:off]) <= set(path)
    assert roads.yards(path) < roads.yards(road[on:off+1])+5
    assert set(road[on+2:off-1]) <= set(nav.find_path(0, road[off], road[on]))


def test_a_short_step_beside_the_road_is_left_alone():
    nav, (road,) = StraightProxy(), roads.roads(0)
    a, b = road[-12], LYDON
    assert a.distance_to(b) > 100
    near = Vec3(-60, -840, 57)
    assert nav.find_path(0, near, b) == [near, b]


GATE, TOWER = Vec3(1300, -4390, 26.5), Vec3(1325.1, -4651.8, 53.8)
TELEPORT, SPLINTERTREE, CROSSROADS = Vec3(1469.85, -4221.52, 58.99), Vec3(2310.5, -2554.7, 102.), Vec3(-441.8, -2596.1, 96.)


def test_kalimdor_roads_pass_nothing_he_cannot_beat():
    """Live 20261226: the straight way to Ashenvale runs through level 28-30 demons."""
    crowd = Crowd(1, 25, 'Scourge')
    assert len(roads.roads(1)) == 6
    for road in roads.roads(1):
        assert len(validate_nav_path(road, road[0], road[-1], max_step=18.)) < 512
        points = [p for p, _ in samples(road)]
        assert not crowd.blocked(points) and len(crowd.fights(points)) <= 3     # the lift road: thunder lizards


def test_creatures_of_a_world_event_are_not_there_all_year():
    """The Scourge Invasion's Herald (16995, level 60) stood in Orgrimmar's front gate."""
    from wotlkbuddy.navigation.crowd_model import load_crowd
    assert 16995 not in load_crowd()[0]


def test_every_way_between_orgrimmar_the_crossroads_and_splintertree_is_by_road():
    nav = StraightProxy()
    for a, b in ((GATE, SPLINTERTREE), (TOWER, SPLINTERTREE), (TELEPORT, SPLINTERTREE), (GATE, CROSSROADS),
                 (TELEPORT, CROSSROADS), (SPLINTERTREE, CROSSROADS)):
        for start, end in ((a, b), (b, a)):
            path = nav.find_path(1, start, end)
            assert len(path) > 100, (start, end)
            assert path[0].distance_to(start) < 3 and path[-1].distance_to(end) < 3


def test_of_two_roads_he_takes_the_shorter():
    path = StraightProxy().find_path(1, SPLINTERTREE, CROSSROADS)
    assert roads.yards(path) < 3400


def test_the_roads_to_stonetalon_and_the_great_lift_have_nothing_he_cannot_beat():
    """The operator 20261227, on safe roads to Stonetalon and Thousand Needles: 'yes'."""
    crossroads, crowd = Vec3(-441.8, -2596.1, 96.2), Crowd(1, 27, 'Scourge')
    for there in (Vec3(967., 1042., 104.8), Vec3(-2384., -1880., 96.), Vec3(-4617., -1852., 86.2)):    # Sun Rock, Taurajo, the lift
        way = StraightProxy().find_path(1, crossroads, there)
        assert len(way) > 100 and way[-1].distance_to(there) < 3
        points = [p for p, _ in samples(way)]
        assert not crowd.blocked(points) and len(crowd.fights(points)) <= 3
