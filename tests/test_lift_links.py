"""Live 20261229-001606: 'no complete way there' up to Freewind Post, nine times, with two lifts beside it."""
import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.elevator import elevator_crossings, load_elevators
from wotlkbuddy.navigation import lift_links as L
from wotlkbuddy.navigation.proxy import NavigationProxy
from wotlkbuddy.questing.elevator_ride import elevator_source

LONGHORN = Vec3(-5454.95, -2442.79, 90.02)      # in Freewind Post
BELOW = Vec3(-5000., -2150., -44.)              # the floor of Thousand Needles
ABOVE = Vec3(-4617., -1852., 86.)               # the Barrens' edge, at the Great Lift


@pytest.fixture(autouse=True)
def forget(monkeypatch):
    monkeypatch.setattr(L, '_landings', {})
    monkeypatch.setattr(L, '_nowhere', {})
    monkeypatch.setattr(L, '_middles', {})


def level(p):
    return next((n for n, z in (('floor', -42.), ('mesa', 89.)) if abs(p.z-z) <= 5.), None)


def mesa(p):
    return level(p) == 'mesa' and p.y < -2300.


def mesh(asked=None, slope=None):
    """Three pieces of ground nothing joins but `slope` yards of a way down."""
    def find(a, b):
        if asked is not None:
            asked.append((a, b))
        piece = lambda p: (level(p), mesa(p))
        if piece(a) == piece(b):
            return [a, b]
        if slope and {piece(a), piece(b)} == {('floor', False), ('mesa', False)}:
            return [a, Vec3(a.x+slope, a.y, a.z), b]
        return [a, Vec3(a.x, a.y+1, a.z)]       # as far as it goes
    return find


def way(start, goal, **kw):
    return L.by_lift(mesh(**kw), lambda p: p, 1, start, goal)


def rides(path):
    return [(c.elevator.entry, c.end.z > c.start.z) for c in elevator_crossings(path, 1)]


def test_up_from_the_floor_by_the_lift_of_freewind_post():
    path = way(BELOW, LONGHORN)
    assert path[0] == BELOW and path[-1] == LONGHORN and [up for _, up in rides(path)] == [True]
    assert elevator_source(path, BELOW, LONGHORN, 1).end.z > 88.


def test_from_the_barrens_down_one_lift_and_up_the_other():
    assert [up for _, up in rides(way(ABOVE, LONGHORN))] == [False, True]
    assert [up for _, up in rides(way(ABOVE, LONGHORN, slope=2000.))] == [False, True]      # not round it on foot
    assert [up for _, up in rides(way(ABOVE, LONGHORN, slope=100.))] == [True]              # a short walk is


def test_far_from_any_lift_or_without_a_way_nothing_is_searched_twice():
    asked = []
    assert L.by_lift(mesh(asked), lambda p: p, 1, BELOW, Vec3(5000., 0., 0.)) is None and not asked
    high = Vec3(-5454., -2442., 300.)
    assert L.by_lift(mesh(asked), lambda p: p, 1, BELOW, high) is None and asked
    asked.clear()
    assert L.by_lift(mesh(asked), lambda p: p, 1, BELOW, high) is None and not asked


def test_the_route_finder_uses_it(monkeypatch):
    proxy = NavigationProxy.__new__(NavigationProxy)
    monkeypatch.setattr('wotlkbuddy.navigation.proxy.along_road', lambda *a: None)
    monkeypatch.setattr(proxy, '_mesh_path', lambda m, a, b, smooth: mesh()(a, b), raising=False)
    monkeypatch.setattr(proxy, 'nearest_point', lambda m, p: p, raising=False)
    monkeypatch.setattr(proxy, 'ask_ahead', lambda *a: None, raising=False)
    path = proxy.find_path(1, BELOW, LONGHORN)
    assert path[-1] == LONGHORN and rides(path)


def test_every_long_lift_has_two_stops_far_apart():
    assert {11898, 11899} <= {e.entry for e in load_elevators() if e.map_id == 1 and e.high-e.low >= 20}


FREEWIND = next(e for e in load_elevators() if e.map_id == 1 and e.entry == 11899 and e.x < -5000)
WAY = (-.707, .707)             # the gangway leads this way from the lift, eleven yards wide


def gangway(p):
    """The ground at Freewind Post: the gangway from the lift, and the mesa 25 yards on."""
    dx, dy = p.x-FREEWIND.x, p.y-FREEWIND.y
    along, across = dx*WAY[0]+dy*WAY[1], dx*WAY[1]-dy*WAY[0]
    on = 7. <= along <= 25. and abs(across) <= 5.5 or along > 25.
    return p if on and abs(p.z-89.3) <= 5. else None


def across(p):
    return abs((p.x-FREEWIND.x)*WAY[1]-(p.y-FREEWIND.y)*WAY[0])


def test_he_waits_for_the_lift_in_the_middle_of_the_gangway():
    """Live 20261229-013356: sent to its edge, and three times over it, 130 yards down."""
    assert across(L.landings(gangway, FREEWIND, 89.03)[0]) < 2.


def test_along_the_gangway_he_keeps_to_the_middle():
    point = lambda along, side: Vec3(FREEWIND.x+WAY[0]*along+WAY[1]*side, FREEWIND.y+WAY[1]*along-WAY[0]*side, 89.3)
    corner = [point(9., 0.), point(25., 5.4), point(60., 30.)]      # from corner to corner, as the mesh has it
    path = L.off_the_edge(gangway, corner, L.lifts_on(1))
    assert path[0] == corner[0] and path[-1] == corner[-1]
    along = lambda p: (p.x-FREEWIND.x)*WAY[0]+(p.y-FREEWIND.y)*WAY[1]
    assert all(across(p) <= 2. for p in path if along(p) < 24.)
    assert all(L._round(gangway, p) >= 3 for p in path[1:-1])
    assert L.off_the_edge(gangway, [BELOW, Vec3(-5100., -2200., -44.)], L.lifts_on(1)) == [BELOW, Vec3(-5100., -2200., -44.)]


def test_up_a_lift_is_not_next_door():
    assert not L.on_this_level(Vec3(-5358., -2482., -44.), Vec3(-5453., -2408., 89.))
    assert L.on_this_level(Vec3(0., 0., 0.), Vec3(30., 0., 12.)) and L.on_this_level(Vec3(0., 0., 0.), Vec3(400., 0., 90.))


def test_the_shortest_ride_and_not_the_long_way_round_on_foot(monkeypatch):
    """Live 20261229-221338: from Freewind Post to the pillars by way of the Great Lift, 4200 yards."""
    asked = []
    foot = Vec3(-4760., -2000., -44.)
    walked = mesh(slope=2300.)(ABOVE, foot)
    ridden = L.shorter_by_lift(mesh(asked, slope=2300.), lambda p: p, 1, ABOVE, foot, walked)
    assert [up for _, up in rides(ridden)] == [False] and L.length(ridden) < 700.
    asked.clear()
    near = [ABOVE, Vec3(-4700., -1852., 86.)]
    assert L.shorter_by_lift(mesh(asked), lambda p: p, 1, *near, near) is near and not asked       # nothing to save
    assert len(rides(way(LONGHORN, Vec3(-5000., -1900., 89.), slope=100.))) == 1


def test_the_bridge_at_darkcloud_pinnacle_and_the_step_behind_it():
    """'Grimtotem Spying' and 'no complete way there', four chests' worth: the walking map has no deck."""
    from wotlkbuddy.navigation.seams import mended
    ground, chest_1, chest_3 = Vec3(-4903.6, -1831.9, 57.3), Vec3(-4922.2, -1831.9, 81.), Vec3(-5184.8, -2164.5, 94.7)

    def piece(p):
        if p.y < -2117. and p.x < -5140.:
            return 'south'
        return 'west' if p.x < -5016. or p.x < -4906. and p.z > 70. and p.y > -1900. else 'east'

    def find(a, b):
        return [a, b] if piece(a) == piece(b) else [a, Vec3(a.x, a.y+1, a.z)]
    for goal in (chest_1, chest_3):
        for a, b in ((ground, goal), (goal, ground)):
            path = mended(find, 1, a, b)
            assert path[0] == a and path[-1] == b and any(p.x == -4957.2 for p in path)


def test_the_same_way_is_asked_for_once(monkeypatch):
    """Live 20261229-221338: 'nothing has changed for 4 minutes', three times, and all of it was planning."""
    proxy, asked = NavigationProxy.__new__(NavigationProxy), []
    monkeypatch.setattr(proxy, '_mesh_path', lambda m, a, b, s: asked.append((a, b)) or [a, b])
    for _ in range(3):
        assert proxy.plain_path(1, BELOW, ABOVE) == [BELOW, ABOVE]
    proxy.plain_path(1, BELOW, ABOVE).append('his own copy')
    assert asked == [(BELOW, ABOVE)] and len(proxy.plain_path(1, BELOW, ABOVE)) == 2


def test_from_freewind_post_down_the_lift_to_a_quest_giver(monkeypatch):
    """Live 20261229-221338: 'no route' to anyone below."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import quest_travel
    here, sent, rode = [LONGHORN], [], []
    nav = NS(find_path=lambda m, a, b: way(a, b) or mesh()(a, b))
    state = NS(player=NS(guid='me', dead=False, in_combat=False), truncated=False, quests=())
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True, keyboard=None)

    def visit(_waypoint=None, **kw):
        sent.append(_waypoint)
        if _waypoint is None:
            return 'there'
        here[0] = _waypoint

    def ride(crossing, **kw):
        rode.append(crossing.end.z)
        here[0] = crossing.destination
    giver = NS(name='Pozzik', entry=4630, position=BELOW, distance=700.)
    where = lambda: (state, NS(map_id=1, position=here[0], z=here[0].z))
    assert quest_travel.visit_remote_quest_giver(giver, location=where, driver=driver, nav=nav, visit=visit,
                                                 ride=ride) == 'there'
    assert len(rode) == 1 and rode[0] < 0 and sent[-1] is None
    route = quest_travel.complete_quest_route(nav, NS(map_id=1, position=LONGHORN), BELOW)
    assert route[-1] == BELOW


def test_a_way_up_is_first_asked_for_from_the_top():
    """Live 20261230-170903: all the land round a pillar was searched for a way up it, for every lift."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.navigation.lift_links import leads
    foot, top, asked = Vec3(0, 0, 0), Vec3(50, 0, 120), []

    def find(ways):
        return lambda a, b: asked.append((a.z, b.z)) or ([a, b] if ways else [a])
    assert not leads(find(False), foot, top) and asked == [(120, 0)]
    asked.clear()
    assert leads(find(True), foot, top) == [foot, top] and leads(find(True), top, foot) == [top, foot]
    assert asked == [(120, 0), (0, 120), (120, 0)]
