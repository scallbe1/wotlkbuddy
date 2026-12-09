from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.npc_escape import escape_path, hazards_changed, retreat_from_blocked_visit
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing import npc_visit


class Mesh:
    def nearest_point(self,map_id,p):
        return p
    def find_path(self,map_id,a,b):
        return (a,b)


def test_escape_can_move_away_without_requiring_route_to_blocked_giver():
    where=NS(map_id=0,position=Vec3(0,0,0))
    hazards=[Vec3(10,0,0),Vec3(15,5,0)]
    path=escape_path(Mesh(),where,hazards,lambda:None)
    assert path is not None and path[-1].x<0
    assert all(path[-1].distance_to(h)>where.position.distance_to(h) for h in hazards)


def test_no_retreat_when_surrounded():
    where=NS(map_id=0,position=Vec3(0,0,0))
    hazards=[Vec3(10,0,0),Vec3(-10,0,0),Vec3(0,10,0),Vec3(0,-10,0)]
    # A missing navmesh must not create a speculative walk.
    mesh=NS(nearest_point=lambda *a:None)
    assert escape_path(mesh,where,hazards,lambda:None) is None


def test_unchanged_patrols_do_not_trigger_another_detour(monkeypatch):
    point=Vec3(10,0,0)
    state=NS()
    where=NS(map_id=0,position=Vec3(0,0,0))
    monkeypatch.setattr(npc_visit,'patrol_hazard_positions',lambda *a:[point])
    search=Mock()
    monkeypatch.setattr(npc_visit,'detour_around_encounters',search)
    result=npc_visit._wait_for_patrol_route(driver=NS(awareness=object()),nav=Mesh(),map_id=0,
        dest=Vec3(40,0,0),rejected=[],guard_retry=lambda:None,supervise=lambda:(state,where),
        sleep=lambda _:None,log=lambda _:None,previous_hazards=[point])
    assert result is None
    search.assert_not_called()
    assert not hazards_changed([point],[Vec3(11,0,0)])
    assert hazards_changed([point],[Vec3(15,0,0)])


def test_retreat_releases_blocked_giver_instead_of_reentering_same_corridor():
    where=NS(map_id=0,position=Vec3(0,0,0))
    arrived=NS(map_id=0,position=Vec3(-12,0,0))
    driver=NS(hunt_travel_kind='npc')
    def walk(path,budget):
        assert driver.hunt_travel_kind=='retreat'
        arrived.position=path[-1]
        return NS(stopped_reason='complete')
    with pytest.raises(EncounterRouteUnavailable,match='deferred after verified retreat'):
        retreat_from_blocked_visit(driver,Mesh(),where,[Vec3(10,0,0)],lambda:None,
                                   walk,lambda:(None,arrived),lambda _:None)
    assert driver.hunt_travel_kind=='npc'
