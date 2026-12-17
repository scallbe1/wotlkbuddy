"""A route that ends at a known lift is still a route.

Live Arlan 20261217-043811: below Anastasia Hartwell in the Undercity the
session would not move -- 'Route requires unverified vertical transport' over
and over -- although elevator 20655 had carried him down earlier the same day
and its crossing sat on the candidate path. The only reason the path was
rejected was that it did not finish at the destination, which lies past the
landing.
"""
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.elevator import Elevator, Stop
from wotlkbuddy.questing.elevator_ride import elevator_source

LIFT = Elevator(entry=20655, map_id=0, x=1544.240, y=240.773, z=-40.783,
                orientation=0.0, half_x=7.77, half_y=7.77, period_ms=5000,
                stops=(Stop(-40.78, 5000), Stop(55.72, 4833)))
# The exact leg 64 from the log: 96.6 yards of rise over 23.5 yards of run.
SHAFT = (Vec3(1532.10, 240.73, -40.78), Vec3(1555.60, 240.71, 55.72))


def test_a_route_that_ends_inside_the_shaft_still_rides_the_lift():
    notes = []
    crossing = elevator_source(SHAFT, SHAFT[0], Vec3(1400., 300., 55.72), 0,
                               log=notes.append, elevators=[LIFT])
    assert crossing is not None
    assert crossing.elevator.entry == 20655
    assert any('Route rides elevator 20655' in n for n in notes)


def test_an_unknown_steep_edge_still_needs_a_complete_route():
    elsewhere = (Vec3(900.0, 900.0, -40.78), Vec3(923.5, 900.0, 55.72))
    assert elevator_source(elsewhere, elsewhere[0], Vec3(1400., 300., 55.72), 0,
                           elevators=[LIFT]) is None
