"""An operator demonstration has to reach the router, or it teaches nothing.

The operator recorded the way around Captain Vachon's tower after the bot had stalled on
the north-east side (run 20261217-041231: fourteen reobservations, no progress).
`record-demo` writes a trail of samples and `recorded_corridors` reads a
resampled polyline; with nothing in between, the next run planned the same
corridor into the same pack of zealots and friars.
"""
import math
from pathlib import Path

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.recorded_corridors import (JOIN_RADIUS, nearby_passage,
                                                    recorded_corridors)

# Where the session stopped, and where Vachon was standing live.
STUCK = Vec3(2162.1, -465.8, 77.9)
VACHON = Vec3(2146.5, -528.4, 81.7)


def _circuit():
    return dict(recorded_corridors(0))['Tirisfal tower circuit (operator demonstrated)']


def test_the_demonstrated_circuit_is_packaged_and_continuous():
    points = _circuit()
    assert len(points) > 40
    assert all(a.distance_to(b) <= 5. for a, b in zip(points, points[1:]))


def test_the_circuit_goes_around_the_tower_instead_of_into_the_pack():
    passage = nearby_passage(_circuit(), STUCK, VACHON)
    assert len(passage) > 40
    # The demonstration leaves to the south and comes back up the far side; the
    # direct line from STUCK to VACHON never passes y -540.
    assert min(point.y for point in passage) < -560.
    assert passage[0].distance_to(STUCK) <= JOIN_RADIUS
    assert passage[-1].distance_to(Vec3(2153.4, -557.3, 79.6)) < 20.
    straight = math.dist((STUCK.x, STUCK.y), (VACHON.x, VACHON.y))
    walked = sum(a.distance_to(b) for a, b in zip(passage, passage[1:]))
    assert walked > straight, 'a corridor shorter than the direct line is not a detour'


def test_a_distant_destination_does_not_join_the_circuit():
    assert nearby_passage(_circuit(), Vec3(1000.0, 1000.0, 40.0), VACHON) == ()


def test_the_converter_resamples_uniformly_and_breaks_at_read_gaps():
    import importlib.util
    from pathlib import Path
    filename = Path(__file__).resolve().parents[1] / 'tools' / 'demo_to_corridor.py'
    spec = importlib.util.spec_from_file_location('demo_to_corridor', filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    trail = [(0.0, 0.0, 0.0)] + [(float(i), 0.0, 0.0) for i in range(1, 11)]
    trail += [(40.0, 0.0, 0.0)] + [(float(i), 0.0, 0.0) for i in range(41, 46)]
    parts = module.corridor_parts(trail, step=3.0)
    assert len(parts) == 2, 'a 30 yard read jump is not a walk'
    for points in parts:
        assert max(math.dist(a, b) for a, b in zip(points, points[1:])) <= 3.000001
    assert parts[0][0] == (0.0, 0.0, 0.0) and parts[1][0] == (40.0, 0.0, 0.0)
