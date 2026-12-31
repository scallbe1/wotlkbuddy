"""Direct tests of profile-constrained search and persistent route exclusion."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.worlddata import Spawn
from wotlkbuddy.questing.hunt_search import search_spawn_candidates, next_unvisited_spawn


def search(**overrides):
    args = dict(spawns=None, world=NS(map_id=0, position=Vec3(0, 0, 0)),
                spec=NS(entry=123, hotspots=(Vec3(100, 0, 0),)),
                allowed_sources=(123,), expected=123, refresh_rounds=0,
                unhittable_positions=[], failed_navigation={},
                reference_search_points=(), collect_items=False,
                nearest_objective_spawns=Mock(return_value=[]),
                distant_objective_spawns=Mock(return_value=[]), log=Mock())
    args.update(overrides)
    return search_spawn_candidates(**args)


def test_local_candidates_sorted_and_exclude_failed_routes_and_blocked_positions():
    nearest = Mock(return_value=[Spawn(123, 0, x, 0, 0) for x in (80, 10, 20, 40)])
    result = search(nearest_objective_spawns=nearest,
                    failed_navigation={(20, 0, 0): RuntimeError('floor')},
                    unhittable_positions=[Vec3(10, 0, 0)])
    assert [p.x for p in result.candidates] == [40, 80]
    assert not result.reference_only and not result.remote_camp
    assert nearest.call_args.kwargs['radius'] == 360


def test_refresh_expands_local_radius():
    nearest = Mock(return_value=[Spawn(123, 0, 100, 0, 0)])
    search(nearest_objective_spawns=nearest, refresh_rounds=1)
    assert nearest.call_args.kwargs['radius'] == 600


def test_distant_database_camp_is_not_a_reference():
    far = Spawn(123, 0, 500, 0, 0)
    result = search(distant_objective_spawns=Mock(return_value=[far]))
    assert result.candidates == [far]
    assert result.remote_camp and not result.reference_only


def test_reference_only_accepts_matching_source_map_and_hotspot():
    valid = Spawn(123, 0, 100, 0, 0)
    result = search(reference_search_points=(
        valid, Spawn(124, 0, 100, 0, 0), Spawn(123, 1, 100, 0, 0),
        Spawn(123, 0, 300, 0, 0)))
    assert result.candidates == [valid]
    assert result.reference_only and not result.remote_camp


def test_rejected_reference_does_not_fall_back_to_xml_hotspot():
    result = search(reference_search_points=(Spawn(124, 0, 100, 0, 0),))
    assert not result.candidates


def test_xml_hotspot_search_only_for_kill_objectives():
    result = search()
    assert result.reference_only and result.remote_camp
    assert result.candidates == [Spawn(123, 0, 100, 0, 0)]
    assert not search(collect_items=True).candidates


def test_spawn_attempt_limit():
    a, b = Spawn(123, 0, 10, 0, 0), Spawn(123, 0, 20, 0, 0)
    assert next_unvisited_spawn([a, b], {(10, 0, 0): 2}) == b
    assert next_unvisited_spawn([a, b], {(10, 0, 0): 2, (20, 0, 0): 2}) is None


def test_density_prefers_isolated_site_over_closest_pack_on_any_map():
    a=Spawn(123,7,30,0,0)
    b=Spawn(123,7,65,0,0)
    rows=[a,Spawn(456,7,32,0,0),Spawn(789,7,33,0,0),b,
          Spawn(999,7,65,0,15)]
    lookup=Mock(side_effect=lambda mid,p,r:[m for m in rows if m.position.distance_to(p)<=r])
    result=search(spawns=NS(nearby=lookup),world=NS(map_id=7,position=Vec3(0,0,0)),
                  nearest_objective_spawns=Mock(return_value=[a,b]))
    assert result.candidates==[b,a]
    assert all(call.args[0]==7 for call in lookup.call_args_list)


def test_local_search_does_not_require_mandatory_xml_camp():
    nearest=Mock(return_value=[Spawn(123,0,250,0,0)])
    result=search(nearest_objective_spawns=nearest,
                  spec=NS(entry=123,hotspots=(Vec3(-100,0,0),)))
    assert nearest.call_args.kwargs['hotspots']==()
    assert result.candidates==[Spawn(123,0,250,0,0)]
    assert not result.remote_camp


def test_creatures_far_from_him_and_from_every_hotspot_are_still_found():
    """Live 20261231-054609: 'No verified nearby creature spawns', with 35 Scarlet Warriors 1,070 yards away."""
    from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase
    from pathlib import Path
    here = NS(map_id=0, position=Vec3(2307, 264, 38))
    with CreatureSpawnDatabase(Path(__file__).parents[1]/'datadb'/'CreatureSpawns.db') as db:
        found = search(spawns=db, world=here, allowed_sources=(1535,), collect_items=True,
                       spec=NS(entry=2875, hotspots=(Vec3(1837, 605, 45),)))
    assert found.remote_camp and not found.reference_only
    assert 1000 < min(p.position.distance_to(here.position) for p in found.candidates) < 1200


def test_he_does_not_go_through_the_undercity_to_a_ledge_beside_his_target():
    """Live 20261231-054609: Captain Perrine, 734 yards from Brill, and the ledge short of him, 1,853 by way of the lift."""
    from wotlkbuddy.questing.hunt_retry import on_the_way
    brill, captain, ledge = Vec3(0, 0, 0), Vec3(700, 0, 0), Vec3(668, 5, 0)
    road = [brill, *(Vec3(x, 0, 0) for x in range(20, 701, 20))]
    nav = lambda to_ledge: NS(find_path=lambda m, a, b: list(road) if b == captain else to_ledge)
    stop = on_the_way(nav([brill, Vec3(0, 900, -40), ledge]), 0, brill, ledge, captain, 32.)
    assert stop in road and 32 <= stop.distance_to(captain) <= 60
    assert on_the_way(nav([]), 0, brill, ledge, captain, 32.) == stop       # no way to it at all
    assert on_the_way(nav([brill, ledge]), 0, brill, ledge, captain, 32.) == ledge
