from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.elite_avoidance import (
    remember_patrol,remembered_patrols,patrol_path_clear,reject_patrol_corridor)
from wotlkbuddy.horde.hunt_routes import detour_around_encounters
from wotlkbuddy.horde.threat_scan import reject_unsafe_corridor
from wotlkbuddy.live.control import LiveControlError


def test_patrol_memory_remains_after_loss_of_visibility_and_is_map_scoped():
    driver=NS()
    p=Vec3(0,0,0)
    remember_patrol(driver,'elite',p,0,now=lambda:100)
    assert remembered_patrols(driver,0,now=lambda:250)==(p,)
    assert not remembered_patrols(driver,1,now=lambda:250)
    assert not remembered_patrols(driver,0,now=lambda:701)


def test_route_cannot_reenter_exclusion_after_escaping():
    p=Vec3(0,0,0)
    assert patrol_path_clear((Vec3(30,0,0),Vec3(60,0,0)),(p,))
    assert not patrol_path_clear((Vec3(30,0,0),Vec3(60,0,0),Vec3(40,0,0)),(p,))
    assert not patrol_path_clear((Vec3(60,0,0),Vec3(-60,0,20)),(p,))
    assert not patrol_path_clear((Vec3(30,0,0),Vec3(20,0,0)),(p,))


def test_missing_patrol_still_blocks_route_and_allows_outward_movement_only():
    driver=NS()
    p=Vec3(0,0,0)
    player=NS(level=14,max_health=237)
    mob=NS(guid='elite',entry=2529,level=24,health=1953,classification='elite',position=p)
    with pytest.raises(LiveControlError,match='stronger patrol'):
        reject_patrol_corridor(driver,player,(mob,),(),Vec3(40,0,0),(Vec3(10,0,0),),lambda _:None,map_id=0)
    with pytest.raises(LiveControlError,match='stronger patrol'):
        reject_patrol_corridor(driver,player,(),(),Vec3(60,0,0),(Vec3(20,0,0),),lambda _:None,map_id=0)
    assert reject_unsafe_corridor(driver,player,(),(),Vec3(30,0,0),(Vec3(60,0,0),),lambda _:None,map_id=0)


def test_detour_does_not_accept_ordinary_pack_clearance_for_elite():
    class Mesh:
        def find_path(self,map_id,a,b):
            return (a,b)
        def nearest_point(self,map_id,p):
            return p
    start,goal=Vec3(-90,30,0),Vec3(90,30,0)
    patrol=Vec3(0,0,0)
    path=detour_around_encounters(Mesh(),0,start,goal,(patrol,),avoid_radius=15,
                                patrol_hazards=(patrol,),candidate_limit=12)
    assert path is None or patrol_path_clear(path,(patrol,))
    assert not patrol_path_clear((start,goal),(patrol,))
