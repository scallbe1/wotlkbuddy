from dataclasses import replace
from unittest.mock import Mock

import pytest

from test_postquest_v021 import snap
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import DeathState, parse_payload
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.lua_corpse_position import resolve_lua_corpse
from wotlkbuddy.live.world_map_catalog import zone_span
from wotlkbuddy.live.world_position import WorldPosition


def setup_marker():
    base = snap()
    player = replace(base.player, dead=True, health=0, map_x=.4, map_y=.5)
    state = replace(base, player=player,
                    death_state=DeathState(True, False, False, 'Tirisfal', .41, .52))
    pos = WorldPosition(player.guid, 0, 1800, 1400, 90, 0, 1)
    span = zone_span('Tirisfal')
    width, height = span.width, span.height
    target = Vec3(pos.x-.02*height, pos.y-.01*width, 95)
    return state, pos, target


def test_lua_marker_world_axes_and_navmesh_height():
    state, pos, target = setup_marker()
    nav = Mock()
    nav.nearest_point.return_value = target
    nav.find_path.return_value = [pos.position, target]
    assert resolve_lua_corpse(state, pos, nav=nav) == (
        0, target.x, target.y, target.z)
    query = nav.nearest_point.call_args_list[0].args[1]
    assert query.x == pytest.approx(target.x)
    assert query.y == pytest.approx(target.y)
    assert query.z == pos.z


def test_no_marker_or_no_mesh_does_not_guess():
    state, pos, _ = setup_marker()
    nav = Mock()
    nav.nearest_point.return_value = None
    with pytest.raises(LiveControlError, match='No reachable'):
        resolve_lua_corpse(state, pos, nav=nav)
    with pytest.raises(LiveControlError, match='marker unavailable'):
        resolve_lua_corpse(replace(state, death_state=DeathState(True, False, False)),
                           pos, nav=nav)


def test_multiple_reachable_floors_rejected():
    state, pos, target = setup_marker()
    nav = Mock()
    upper = Vec3(target.x, target.y, target.z+20)
    nav.nearest_point.side_effect = lambda _map, q: upper if q.z > 100 else target
    nav.find_path.side_effect = lambda _map, start, end: [start, end]
    with pytest.raises(LiveControlError, match='multiple reachable'):
        resolve_lua_corpse(state, pos, nav=nav)


def test_lua_extended_death_row():
    prefix = (b'P\tAarr\t0x000000000000025F\t5\t0\t60\t0\t1'
              b'\t.2\t.3\t2\t12\tDeathknell\t\t\n')
    state = parse_payload(prefix+b'DS\t1\t0\t0\tTirisfal\t.22\t.31\n', 2)
    assert state.death_state == DeathState(True, False, False, 'Tirisfal', .22, .31)
    assert parse_payload(prefix+b'DS\t1\t0\t0\n', 3).death_state.corpse_map_name is None


def test_deathknell_parent_selected_before_player_and_corpse_samples():
    from pathlib import Path
    addon = (Path(__file__).resolve().parents[1] / 'addons' /
             'WotLKBuddyTelemetry' / 'WotLKBuddyTelemetry.lua')
    text = addon.read_text(encoding='utf-8')
    helper = text[text.index('local function selectGhostMap()'):
                  text.index('local function tickData()')]
    assert "GetMapInfo() ~= 'DeathknellStart'" in helper
    assert "GetMapInfo() == 'Tirisfal'" in helper
    assert 'SetMapZoom(2, index)' in helper
    tick = text[text.index('local function tickData()'):]
    assert (tick.index('if ghostMap then selectGhostMap() end') <
            tick.index("local px, py = GetPlayerMapPosition('player')") <
            tick.index('local cx, cy = GetCorpseMapPosition()'))
    # Never alias DeathknellStart coordinates to Tirisfal's scale.
    assert zone_span('DeathknellStart') is None


def test_unreachable_body_has_reachable_reclaim_ring():
    state,pos,target=setup_marker()
    nav=Mock()
    def nearest(_map,q):
        if Vec3(q.x,q.y,target.z).distance_to(target)<3:
            return target
        if abs(q.z-target.z)<=8:
            return Vec3(q.x,q.y,target.z)
        return None
    nav.nearest_point.side_effect=nearest
    nav.find_path.side_effect=lambda m,a,b: [a,a] if b==target else [a,b]
    assert resolve_lua_corpse(state,pos,nav=nav)==pytest.approx((0,target.x,target.y,target.z))


def test_off_mesh_marker_keeps_original_xy_and_uses_reachable_ring_elevation():
    state,pos,target=setup_marker()
    nav=Mock()
    def nearest(_map,q):
        xy=Vec3(q.x,q.y,target.z).distance_to(target)
        if 25<=xy<=36 and abs(q.z-target.z)<=8:
            return Vec3(q.x,q.y,target.z)
        return None
    nav.nearest_point.side_effect=nearest
    nav.find_path.side_effect=lambda m,a,b:[a,b]
    logs=[]
    assert resolve_lua_corpse(state,pos,nav=nav,log=logs.append)==pytest.approx((0,target.x,target.y,target.z))
    assert any('live reclaim readiness required' in msg for msg in logs)


def test_partial_ring_routes_are_rejected():
    state,pos,target=setup_marker()
    nav=Mock()
    nav.nearest_point.side_effect=lambda m,q:Vec3(q.x,q.y,target.z) if abs(q.z-target.z)<=8 else None
    nav.find_path.side_effect=lambda m,a,b:[a,Vec3(a.x+1,a.y,a.z)]
    with pytest.raises(LiveControlError,match='No reachable'):
        resolve_lua_corpse(state,pos,nav=nav)


def test_projection_beyond_bound_reports_distant_marker():
    from math import hypot
    from wotlkbuddy.live.lua_corpse_position import CorpseMarkerDistant
    state, pos, _ = setup_marker()
    far = replace(state, death_state=replace(
        state.death_state, corpse_map_x=.62, corpse_map_y=.72))
    with pytest.raises(CorpseMarkerDistant) as caught:
        resolve_lua_corpse(far, pos, nav=Mock())
    assert caught.value.map_id == 0
    assert hypot(caught.value.x - pos.x, caught.value.y - pos.y) > 800


def test_resolver_retains_exact_reclaim_route_for_navigation():
    from wotlkbuddy.questing.death_recovery import choose_corpse_approach
    from wotlkbuddy.live.lua_corpse_position import ResolvedCorpse
    from math import atan2,cos,sin
    state,pos,body=setup_marker()
    angle=atan2(pos.y-body.y,pos.x-body.x)
    ring=Vec3(body.x+28*cos(angle),body.y+28*sin(angle),body.z+5)
    nav=Mock()
    def nearest(m,q):
        if Vec3(q.x,q.y,body.z).distance_to(body)<3:
            return body
        if ring.distance_to(q)<=6:
            return ring
        return None
    nav.nearest_point.side_effect=nearest
    nav.find_path.side_effect=lambda m,a,b: [a,ring] if b==ring else []
    resolved=resolve_lua_corpse(state,pos,nav=nav)
    assert isinstance(resolved,ResolvedCorpse)
    assert tuple(resolved)==pytest.approx((0,body.x,body.y,body.z))
    assert resolved.approaches[0][-1].distance_to(ring)<.001
    nav.reset_mock()
    # This is the only reachable endpoint; the old 33-yard search cannot
    # reproduce it. Retain the verified path, not just the inferred body Z.
    chosen=choose_corpse_approach(nav,0,pos,body,observe=lambda:(state,pos),
        sleep=lambda _:None,log=lambda _:None,approaches=resolved.approaches)
    assert chosen==resolved.approaches[0]
    nav.find_path.assert_not_called()


def test_reclaim_route_from_stale_start_is_not_reused():
    from wotlkbuddy.questing.death_recovery import choose_corpse_approach
    state,pos,body=setup_marker()
    old=Vec3(pos.x+20,pos.y,pos.z)
    nav=Mock()
    nav.find_path.return_value=[pos.position,body]
    chosen=choose_corpse_approach(nav,0,pos,body,observe=lambda:(state,pos),
        sleep=lambda _:None,log=lambda _:None,approaches=((old,body),))
    assert chosen[0]==pos.position
    nav.find_path.assert_called()


def test_long_connected_corpse_route_is_retained_instead_of_ghost_exploration():
    from wotlkbuddy.questing.death_recovery import choose_corpse_approach
    state,pos,body=setup_marker()
    # Marker is close in XY, but the connected mesh makes a long detour.
    corner=Vec3(pos.x+450,pos.y,pos.z)
    far_corner=Vec3(pos.x+450,body.y,body.z)
    nav=Mock()
    nav.nearest_point.return_value=body
    nav.find_path.return_value=[pos.position,corner,far_corner,body]
    resolved=resolve_lua_corpse(state,pos,nav=nav)
    assert tuple(resolved)==(0,body.x,body.y,body.z)
    assert resolved.approaches
    path=resolved.approaches[0]
    assert sum(a.distance_to(b) for a,b in zip(path,path[1:]))>800
    nav.reset_mock()
    assert choose_corpse_approach(nav,0,pos,body,observe=lambda:(state,pos),
        sleep=lambda _:None,log=lambda _:None,approaches=resolved.approaches)==path
    nav.find_path.assert_not_called()
