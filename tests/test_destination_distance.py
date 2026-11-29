from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.travel_session import DestinationDistance


def test_distance_updates_at_natural_stops_without_spam():
    clock = [0.]
    callback, guard = Mock(), Mock()
    destination = Vec3(100, 0, 0)
    display = DestinationDistance(callback, destination, guard, now=lambda: clock[0])
    display.update(Vec3(0, 0, 0))
    clock[0] = 2.
    display.update(Vec3(20, 0, 0))
    clock[0] = 5.
    display.update(Vec3(40, 0, 0))
    clock[0] = 10.
    display.update(Vec3(40, 0, 0))
    assert [call.args for call in callback.call_args_list] == [
        (destination, Vec3(0, 0, 0)), (destination, Vec3(40, 0, 0))]
    assert guard.call_count == 2
