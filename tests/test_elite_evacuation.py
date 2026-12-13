"""Evacuation from a live elite, by that elite's own range (no fixed buffers)."""
from types import SimpleNamespace as NS
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import remember_patrol,remembered_patrols
from wotlkbuddy.questing.elite_evacuation import (
    EliteEvacuation,hunt_move_with_evacuation,patrol_scan_gate,threat_zones)
from wotlkbuddy.live.control import LiveControlError

SON='0xF1300009E1004A65'     # Son of Arugal (entry 2529): 32 yards at level 19


class Mesh:
    def nearest_point(self,map_id,point):
        return point
    def find_path(self,map_id,a,b):
        return (a,b)


def test_inside_his_range_he_moves_out_to_just_past_it():
    driver=NS(player_level=19)
    state=NS(player=NS(in_combat=False))
    where=NS(map_id=0,position=Vec3(20,0,0))
    def original(s):
        remember_patrol(driver,SON,Vec3(0,0,0),0)
        raise LiveControlError('Unsafe encounter: stronger patrol near route')
    def escape(s,path):
        assert driver.hunt_travel_kind=='elite_evacuation'
        where.position=path[-1]
    with pytest.raises(EliteEvacuation,match='area evacuated'):
        hunt_move_with_evacuation(state,driver=driver,nav=Mesh(),capture=lambda:state,
            guard=lambda _:None,world_position=lambda _:(1,where),
            move=original,escape_move=escape,log=lambda _:None)
    assert where.position.x>=32+10


def test_only_inside_his_range_is_an_evacuation():
    driver=NS(hunt_evacuation_enabled=True,player_level=19)
    remember_patrol(driver,SON,Vec3(0,0,0),0)
    player=NS(level=19,max_health=377)
    assert [round(r) for _,r in threat_zones(driver,0)]==[32]
    with pytest.raises(EliteEvacuation,match='evacuation required'):
        patrol_scan_gate(driver,player,(),(),Vec3(25,0,0),(Vec3(30,0,0),),lambda _:None,map_id=0)
    # 45 yards out (inside the old 50 and 90-yard buffers): carry on.
    assert not patrol_scan_gate(driver,player,(),(),Vec3(45,0,0),(Vec3(55,0,0),),
                                lambda _:None,map_id=0)
    driver.hunt_travel_kind='elite_evacuation'
    assert patrol_scan_gate(driver,player,(),(),Vec3(25,0,0),(Vec3(40,0,0),),lambda _:None,map_id=0)


def test_patrol_footprint_survives_movement():
    driver=NS()
    old,new=Vec3(0,0,0),Vec3(30,0,0)
    remember_patrol(driver,'elite',old,0,now=lambda:100)
    remember_patrol(driver,'elite',new,0,now=lambda:110)
    assert {(z.x,z.y,z.z) for z in remembered_patrols(driver,0,now=lambda:120)}=={(0,0,0),(30,0,0)}


def test_a_standing_elite_64y_away_does_not_empty_the_camp():
    """Live 20261212-034226: the Son of Arugal at his spawn, 64y from the
    recorded corridor, evacuated the spider camp twice though he never moved."""
    driver=NS(hunt_evacuation_enabled=True,player_level=18)
    remember_patrol(driver,SON,Vec3(714,1462,62),0)
    player=NS(level=18,max_health=362)
    assert not patrol_scan_gate(driver,player,(),(),Vec3(675,1411,70),(Vec3(660,1400,78),),
                                lambda _:None,map_id=0)
    assert not patrol_scan_gate(driver,player,(),(),Vec3(690,1430,66),(Vec3(680,1420,68),),
                                lambda _:None,map_id=0)          # 40 yards: outside his 33
    with pytest.raises(EliteEvacuation,match='evacuation required'):
        patrol_scan_gate(driver,player,(),(),Vec3(700,1445,64),(Vec3(698,1440,64),),
                         lambda _:None,map_id=0)
