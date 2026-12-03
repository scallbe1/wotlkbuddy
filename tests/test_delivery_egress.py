from types import SimpleNamespace as NS
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.delivery_egress import object_egress_legs,travel_with_egress


def test_completed_object_delivery_leaves_building_in_short_first_segment():
    points=[Vec3(x,0,0) for x in range(0,601,10)]
    profile=NS(quests=[NS(quest_id=1,objectives=[NS(kind='UseObject',hotspots=[points[0]])])])
    legs=object_egress_legs(profile,1,points[0],points)
    assert legs[0][-1]==Vec3(60,0,0)
    assert legs[-1][-1]==points[-1]
    assert len(legs)==3
    driver=NS()
    def travel(segment,**kwargs):
        assert driver.objective_clearance_active
        assert kwargs['waypoint_spacing']==6
        assert kwargs['max_aggro_fights']==5
        return 'ok'
    assert travel_with_egress(travel,driver,legs[0],close_egress=True)=='ok'
    assert not driver.objective_clearance_active
