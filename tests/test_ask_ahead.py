"""Live 20261230-162956: 42 seconds beside his body, for 4,400 questions to the map helper one by one."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation import lift_links, proxy, worker
from wotlkbuddy.questing import resurrection_site as R


class Flat:
    """The helper's own code over flat ground; every trip through the pipe is counted."""

    def nearest_point(self, _, p):
        return Vec3(p.x, p.y, 0.)

    def find_path(self, _, a, b, smooth=True):
        if b.x > 9000:
            raise RuntimeError('no tile')
        return [a, b]


def helper():
    nav = proxy.NavigationProxy('python', 'dll')
    nav.trips = []

    def request(payload, **_):
        nav.trips.append(payload)
        got = worker.process_request(Flat(), payload)
        if not got['ok']:
            raise RuntimeError(got['error'])
        return got['result']
    nav._request = request
    return nav


def test_many_questions_take_one_trip_and_none_is_asked_twice():
    nav, points = helper(), [Vec3(i, 1, 2) for i in range(150)]
    proxy.ahead(nav, 1, points, [(points[0], p) for p in points[1:10]])
    assert len(nav.trips) == 2
    assert [nav.nearest_point(1, p) for p in points] == [Vec3(p.x, 1, 0.) for p in points]
    assert nav._known_path(1, points[0], points[3], True) == [points[0], points[3]] and len(nav.trips) == 2


def test_one_without_an_answer_is_asked_by_itself():
    nav, a = helper(), Vec3(0, 0, 0)
    proxy.ahead(nav, 1, ways=[(a, Vec3(9500, 0, 0)), (a, Vec3(5, 0, 0))])
    assert nav._known_path(1, a, Vec3(5, 0, 0), True) and len(nav.trips) == 1
    try:
        nav._known_path(1, a, Vec3(9500, 0, 0), True)
    except RuntimeError:
        assert len(nav.trips) == 2


def test_a_place_to_get_up_takes_a_few_trips():
    nav, corpse = helper(), Vec3(-5088., -2344., 0.)
    sites = R.plan_resurrection_sites(nav, 1, Vec3(-5121., -2350., 0.), corpse, (Vec3(-5100., -2360., 0.),), scout=True)
    assert len(sites) == 12 and len(nav.trips) < 30


def test_the_landings_of_every_lift_he_meets_are_known():
    lifts = [e for m in (0, 1) for e in lift_links.lifts_on(m)]
    assert lifts and all(lift_links._known_landings()[e.map_id, e.x, e.y, s.z] for e in lifts for s in e.stops)


def test_a_helper_that_cannot_do_many_is_asked_one_by_one():
    proxy.ahead(NS(), 1, [Vec3(0, 0, 0)])
