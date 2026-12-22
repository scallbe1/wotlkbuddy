"""The operator recorded the way to Ivar the Foul's house (demo 20261219-222115) after
the bot circled the house with the wall between them (run 20261220-040351)."""
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.recorded_corridors import recorded_corridors, track_toward

IVAR = Vec3(1277.4, 1286.3, 53.0)
NAME = "Silverpine Ivar the Foul's house approach (operator demonstrated)"


def test_the_recording_is_packaged_and_continuous():
    points = dict(recorded_corridors(0))[NAME]
    assert len(points) >= 20
    assert all(a.distance_to(b) <= 5. for a, b in zip(points, points[1:]))


def test_from_the_west_road_he_follows_it_to_the_front_of_the_house():
    found = track_toward(0, Vec3(1229.6, 1287.0, 49.1), IVAR, 60.)
    assert found is not None and found[0] == NAME
    end = found[1][-1]
    assert end.distance_to(IVAR) < 20 and end.y < IVAR.y     # the south front, not round the back
