from unittest.mock import Mock
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.resurrection_site import acceptable_site,plan_resurrection_sites,approach_path,nearby_threats


def test_selects_reachable_offset_away_from_hostile_spawns():
    corpse=Vec3(0,0,0)
    origin=Vec3(70,0,0)
    hazards=(Vec3(25,0,0),Vec3(0,0,0))
    nav=Mock()
    nav.nearest_point.side_effect=lambda _,p:p
    nav.find_path.side_effect=lambda _,a,b:[a,b]
    sites=plan_resurrection_sites(nav,0,origin,corpse,hazards)
    assert sites
    for point,path in sites:
        assert acceptable_site(point,corpse,hazards)
        assert 18<=point.distance_to(corpse)<=39
        assert len(nearby_threats(point,hazards))==0
        assert path[-1].distance_to(point) <= 1e-9  # interpolation roundoff only


def test_no_safe_navmesh_site_does_not_fall_back_to_corpse():
    nav=Mock()
    nav.nearest_point.return_value=None
    assert not plan_resurrection_sites(nav,0,Vec3(70,0,0),Vec3(0,0,0),())
    assert not acceptable_site(Vec3(0,0,0),Vec3(0,0,0),())


def test_ghost_approaches_even_if_static_spawns_cover_every_site():
    corpse=Vec3(0,0,0)
    origin=Vec3(150,0,0)
    nav=Mock()
    nav.find_path.side_effect=lambda _,a,b:[a,b]
    nav.nearest_point.side_effect=lambda _,p:p
    route=approach_path(nav,0,origin,corpse)
    assert route[0]==origin
    assert 0<route[-1].distance_to(corpse)<=42
    hints=tuple(Vec3(x,y,0) for x in range(-40,41,5) for y in range(-40,41,5))
    sites=plan_resurrection_sites(nav,0,route[-1],corpse,(),spawn_hints=hints)
    assert sites
    assert all(acceptable_site(p,corpse,()) for p,_ in sites)


def test_even_single_enemy_prevents_reclaim():
    corpse=Vec3(0,0,0)
    site=Vec3(32,0,0)
    assert acceptable_site(site,corpse,())
    assert not acceptable_site(site,corpse,(Vec3(34,0,0),))
    assert not acceptable_site(site,corpse,(Vec3(34,0,0),Vec3(32,5,0)))


def test_zero_threat_sites_rank_before_one_threat_sites():
    corpse=Vec3(0,0,0)
    nav=Mock()
    nav.nearest_point.side_effect=lambda _,p:p
    nav.find_path.side_effect=lambda _,a,b:[a,b]
    hazards=(Vec3(32,0,0),)
    sites=plan_resurrection_sites(nav,0,Vec3(40,0,0),corpse,hazards)
    assert sites and not nearby_threats(sites[0][0],hazards)


def test_patrol_window_waits_at_current_position_until_no_enemy_remains():
    from types import SimpleNamespace
    from wotlkbuddy.questing.resurrection_site import watch_reclaim_window
    corpse=Vec3(0,0,0)
    site=Vec3(32,0,0)
    fixed=Vec3(34,0,0)
    patrol=Vec3(32,8,0)
    nav=Mock()
    nav.find_path.side_effect=lambda _,a,b:[a,b]
    state=SimpleNamespace(player=SimpleNamespace(dead=True),
                          death_state=SimpleNamespace(ghost=True,retrieve_ready=True))
    position=SimpleNamespace(position=site,map_id=0)
    t=[0.]
    def sleep(s):
        t[0]+=s
    def hazards(*_):
        return (fixed,patrol) if t[0]<4 else ((fixed,) if t[0]<8 else (Vec3(70,0,0),))
    result=watch_reclaim_window(sample=lambda:(state,position),
        read_hazards=hazards,corpse=corpse,nav=nav,map_id=0,
        sleep=sleep,now=lambda:t[0])
    assert result==site
    assert 8.5<=t[0]<10


def test_two_stationary_enemies_never_authorize_reclaim():
    from types import SimpleNamespace
    from wotlkbuddy.questing.resurrection_site import watch_reclaim_window
    corpse=Vec3(0,0,0)
    site=Vec3(32,0,0)
    state=SimpleNamespace(player=SimpleNamespace(dead=True),
                          death_state=SimpleNamespace(ghost=True,retrieve_ready=True))
    position=SimpleNamespace(position=site,map_id=0)
    nav=Mock()
    t=[0.]
    def sleep(s):
        t[0]+=s
    result=watch_reclaim_window(sample=lambda:(state,position),
        read_hazards=lambda *_:(Vec3(34,0,0),Vec3(32,8,0)),
        corpse=corpse,nav=nav,map_id=0,sleep=sleep,now=lambda:t[0],patrol_seconds=3)
    assert result is None


def test_long_detour_reduces_local_aggro_estimate_but_unknown_path_does_not():
    from wotlkbuddy.questing.resurrection_site import local_reclaim_threats
    site=Vec3(32,0,0)
    enemy=Vec3(45,0,0)
    nav=Mock()
    nav.find_path.return_value=[site,Vec3(32,25,0),Vec3(45,25,0),enemy]
    assert not local_reclaim_threats(nav,0,site,(enemy,))
    nav.find_path.return_value=[]
    assert local_reclaim_threats(nav,0,site,(enemy,))==(enemy,)


def test_rest_route_moves_away_from_single_enemy():
    from wotlkbuddy.questing.resurrection_site import plan_rest_site
    nav=Mock()
    nav.nearest_point.side_effect=lambda _,p:p
    nav.find_path.side_effect=lambda _,a,b:[a,b]
    origin=Vec3(0,0,0)
    enemy=Vec3(14,0,0)
    path=plan_rest_site(nav,0,origin,(enemy,),route_hints=(Vec3(-20,0,0),))
    assert path
    assert path[-1].distance_to(enemy)>=20


def test_reclaim_range_is_a_3d_sphere_not_a_same_floor_ring():
    from wotlkbuddy.questing.resurrection_site import in_reclaim_ring
    corpse=Vec3(0,0,0)
    assert in_reclaim_ring(Vec3(25,0,28),corpse)
    assert in_reclaim_ring(Vec3(25,0,-28),corpse)
    assert not in_reclaim_ring(Vec3(30,0,28),corpse)
    assert not in_reclaim_ring(Vec3(0,0,40),corpse)


def test_search_finds_safe_upper_floor_when_body_floor_is_crowded():
    corpse=Vec3(3043.,675.05,62.51)
    origin=Vec3(3015.57,669.26,90.25)
    surface=Vec3(3019.56,669.93,90.40)
    nav=Mock()
    # The only safe nearby terrain is on the upper floor, 28y above
    # the corpse. There is no nearest-point result on the intermediate floors.
    nav.nearest_point.side_effect=lambda _,p: surface if p.distance_to(surface)<4 else None
    nav.find_path.side_effect=lambda _,a,b:[a,b]
    hazards=(Vec3(3025,670,62),Vec3(3021,665,62),Vec3(3030,675,62))
    sites=plan_resurrection_sites(nav,0,origin,corpse,hazards,scout=True)
    assert sites and sites[0][0]==surface and sites[0][1][-1]==surface
    assert surface.distance_to(corpse)>34


def test_upper_floor_route_hint_still_requires_complete_reachable_path():
    corpse=Vec3(0,0,0)
    origin=Vec3(30,0,28)
    upper=Vec3(24,0,28)
    nav=Mock()
    nav.nearest_point.return_value=None
    nav.find_path.return_value=[origin,Vec3(29,0,28)]
    assert not plan_resurrection_sites(nav,0,origin,corpse,(),route_points=(upper,))
    nav.find_path.return_value=[origin,upper]
    assert plan_resurrection_sites(nav,0,origin,corpse,(),route_points=(upper,))[0][0]==upper


def test_reclaim_route_samples_include_outer_shell_crossing():
    from wotlkbuddy.questing.resurrection_site import reclaim_route_samples
    corpse=Vec3(0,0,0)
    path=(Vec3(32,0,28),Vec3(18,0,28))
    samples=tuple(reclaim_route_samples(path,corpse))
    assert len(samples)==3
    assert samples[1].z==28 and 37.49<=samples[1].distance_to(corpse)<=37.5


def test_upper_floor_reclaim_requires_live_ready_and_no_local_attackers():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.resurrection_site import watch_reclaim_window
    corpse=Vec3(0,0,0)
    upper=Vec3(24,0,28)
    state=NS(player=NS(dead=True),death_state=NS(ghost=True,retrieve_ready=False))
    position=NS(position=upper,map_id=0)
    nav=Mock()
    def watch(hazards):
        t=[0.]
        def sleep(seconds):
            t[0]+=seconds
        return watch_reclaim_window(sample=lambda:(state,position),read_hazards=lambda *_:hazards,
            corpse=corpse,nav=nav,map_id=0,sleep=sleep,now=lambda:t[0],reclaim_seconds=3)
    assert watch((Vec3(24,0,0),)) is None
    state.death_state.retrieve_ready=True
    assert watch((Vec3(24,0,0),))==upper
    assert watch((Vec3(24,1,28),)) is None
