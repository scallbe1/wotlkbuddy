from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.travel_lookahead import corner_aim

def test_gentle_corner_anticipates_earlier_without_leaving_arrival_envelope():
    path=(Vec3(0,0,0),Vec3(10,0,0),Vec3(20,3,0))
    aim=corner_aim(path,1,Vec3(5,0,0),1.8)
    assert aim.x>10 and aim.y>0
    assert aim.distance_to(path[1])<=.9

def test_sharp_corner_and_floor_change_keep_exact_target():
    for path in ((Vec3(0,0,0),Vec3(10,0,0),Vec3(10,10,0)),
                 (Vec3(0,0,0),Vec3(10,0,0),Vec3(20,0,5))):
        assert corner_aim(path,1,Vec3(5,0,0),1.8)==path[1]
