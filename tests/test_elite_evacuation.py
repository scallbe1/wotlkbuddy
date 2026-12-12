from types import SimpleNamespace as NS
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import remember_patrol,remembered_patrols
from wotlkbuddy.questing.elite_evacuation import (
    EliteEvacuation,hunt_move_with_evacuation,patrol_scan_gate)
from wotlkbuddy.live.control import LiveControlError


class Mesh:
    def nearest_point(self,map_id,point):
        return point
    def find_path(self,map_id,a,b):
        return (a,b)


def test_patrol_detection_preempts_camp_retry_and_moves_out():
    driver=NS()
    state=NS(player=NS(in_combat=False))
    where=NS(map_id=0,position=Vec3(40,0,0))
    def original(s):
        remember_patrol(driver,'elite',Vec3(0,0,0),0)
        raise LiveControlError('Unsafe encounter: stronger patrol near route')
    def escape(s,path):
        assert driver.hunt_travel_kind=='elite_evacuation'
        where.position=path[-1]
    with pytest.raises(EliteEvacuation,match='area evacuated'):
        hunt_move_with_evacuation(state,driver=driver,nav=Mesh(),capture=lambda:state,
            guard=lambda _:None,world_position=lambda _:(1,where),
            move=original,escape_move=escape,log=lambda _:None)
    assert where.position.x>=90


def test_bear_pull_is_not_allowed_just_beyond_old_50_yard_boundary():
    driver=NS(hunt_evacuation_enabled=True)
    remember_patrol(driver,'elite',Vec3(-15,0,0),0)
    remember_patrol(driver,'elite',Vec3(0,0,0),0)  # it walks: a patrol
    player=NS(level=14,max_health=237)
    with pytest.raises(EliteEvacuation,match='evacuation required'):
        patrol_scan_gate(driver,player,(),(),Vec3(65,0,0),(Vec3(75,0,0),),lambda _:None,map_id=0)
    driver.hunt_travel_kind='elite_evacuation'
    assert patrol_scan_gate(driver,player,(),(),Vec3(65,0,0),(Vec3(75,0,0),),lambda _:None,map_id=0)
    assert patrol_scan_gate(driver,player,(),(),Vec3(95,0,0),(Vec3(110,0,0),),lambda _:None,map_id=0)


def test_patrol_footprint_survives_movement():
    driver=NS()
    old,new=Vec3(0,0,0),Vec3(30,0,0)
    remember_patrol(driver,'elite',old,0,now=lambda:100)
    remember_patrol(driver,'elite',new,0,now=lambda:110)
    assert set(remembered_patrols(driver,0,now=lambda:120))=={old,new}


def test_a_standing_elite_64y_away_does_not_empty_the_camp():
    """Live 20261212-034226: the Son of Arugal at his spawn, 64y from the
    recorded corridor, evacuated the spider camp twice though he never moved."""
    driver=NS(hunt_evacuation_enabled=True)
    remember_patrol(driver,'son',Vec3(714,1462,62),0)
    remember_patrol(driver,'son',Vec3(715,1461,62),0)
    player=NS(level=18,max_health=362)
    assert not patrol_scan_gate(driver,player,(),(),Vec3(675,1411,70),(Vec3(660,1400,78),),
                                lambda _:None,map_id=0)
    with pytest.raises(EliteEvacuation,match='evacuation required'):
        patrol_scan_gate(driver,player,(),(),Vec3(690,1430,66),(Vec3(680,1420,68),),
                         lambda _:None,map_id=0)
