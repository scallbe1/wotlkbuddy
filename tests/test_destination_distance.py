from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.travel_session import publish_route_start


def test_ghost_segments_never_open_chat_for_coordinates():
    distance, coordinates = Mock(), Mock()
    publish_route_start(Vec3(100,0,0), Vec3(0,0,0), Mock(), ghost_only=True,
                        destination_status=coordinates, distance_status=distance)
    coordinates.assert_not_called()
    distance.assert_not_called()


def test_route_start_guards_before_publishing():
    events = []
    publish_route_start(Vec3(100,0,0), Vec3(0,0,0), lambda: events.append('guard'),
                        ghost_only=False, destination_status=lambda p: events.append(p),
                        distance_status=None)
    assert events == ['guard', Vec3(100,0,0)]
