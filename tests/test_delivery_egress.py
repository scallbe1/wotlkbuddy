from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.delivery_egress import object_egress_legs
from wotlkbuddy.questing.profile import QuestingProfile, ObjectiveSpec, QuestSpec, Source
from wotlkbuddy.questing.return_turnin import travel_delivery_slice
from wotlkbuddy.live.control import LiveControlError


def test_completed_object_delivery_leaves_building_in_short_first_segment():
    points=[Vec3(x,0,0) for x in range(0,601,10)]
    spec=ObjectiveSpec('CollectItem',1234,1,(Source('gameobject',5678,'Book'),),(points[0],))
    profile=QuestingProfile('test','', (QuestSpec(1,'Collect book',(spec,)),),(),(),.2,2,())
    legs=object_egress_legs(profile,1,points[0],points)
    assert legs[0][-1]==Vec3(60,0,0)
    assert legs[-1][-1]==points[-1]
    assert len(legs)==3
    driver=NS()
    def travel(segment,**kwargs):
        assert driver.objective_clearance_active
        assert kwargs['waypoint_spacing']==6
        assert kwargs['max_aggro_fights']==5
        assert kwargs['threat_check_yards']==5
        assert 'close_egress' not in kwargs
        return NS(stopped_reason='complete')
    result=travel_delivery_slice(travel,driver,points[0],points[-1],print,legs[0],close_egress=True)
    assert result.stopped_reason=='complete'
    assert not driver.objective_clearance_active


def test_ordinary_delivery_preserves_original_travel_options():
    driver=NS(objective_clearance_active=True)
    points=[Vec3(0,0,0),Vec3(10,0,0)]
    def travel(segment,**kwargs):
        assert not driver.objective_clearance_active
        assert kwargs==dict(waypoint_spacing=18.,threat_check_yards=14.)
        return NS(stopped_reason='complete')
    travel_delivery_slice(travel,driver,*points,print,points,waypoint_spacing=18.,threat_check_yards=14.)
    assert driver.objective_clearance_active


def test_egress_failure_restores_policy():
    driver=NS(objective_clearance_active=False)
    points=[Vec3(0,0,0),Vec3(10,0,0)]
    def travel(segment,**kwargs):
        assert driver.objective_clearance_active
        raise LiveControlError('Unsafe player state')
    with pytest.raises(LiveControlError,match='Unsafe player state'):
        travel_delivery_slice(travel,driver,*points,print,points,close_egress=True)
    assert not driver.objective_clearance_active
