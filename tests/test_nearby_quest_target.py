"""Regression: a close quest enemy should not be displaced by terrain recovery."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.entrance_model import EntranceMemory, advance_entrance
from wotlkbuddy.questing.hunt_terrain import HuntTerrain
from wotlkbuddy.questing.hunt_targeting import acquire_hunt_target


def mob(guid, x, z=0):
    return NS(guid=guid, entry=1501, health=42, position=Vec3(x, 0, z))


def snapshot(guid):
    return NS(player=NS(guid='player', target_guid=guid, in_combat=False),
              combat_target=NS(entry_id=1501, attackable=True, dead=False,
                               fireball_in_range=True))


def test_nearby_target_selected_before_max_range_target():
    where = NS(position=Vec3(0, 0, 0), z=0)
    awareness = NS(read=Mock(return_value=[mob('far', 32), mob('near', 5)]),
                   acquire=Mock(return_value=snapshot('near')))
    driver = NS(awareness=awareness, chat=Mock())
    state = snapshot('far')
    result = acquire_hunt_target(state, driver=driver, spec=NS(sources=()),
        allowed_sources=(1501,), unhittable_guids=set(), force_spawn_search=False,
        world_position=lambda _: (1, where), fresh=Mock(), log=Mock(),
        creature_entry_from_guid=lambda _: 1501)
    assert result.player.target_guid == 'near'
    awareness.acquire.assert_called_once_with(state, 'near', 1501)


def test_close_in_range_target_overrides_stale_entrance_without_movement():
    where = NS(map_id=0, position=Vec3(0, 0, 0))
    near = mob('near', 4.5, 2.5)
    far = mob('far', 32)
    terrain = HuntTerrain(entrance=EntranceMemory(0, 1501, 'far', far.position))
    state = snapshot('near')
    routes = NS(route_replans=2, force_spawn_search=False)
    driver = NS(active_quest_entries=(1501,), awareness=NS(
        read=lambda *_: [near, far], _guard=Mock()))
    navigate = Mock()
    assert advance_entrance(terrain, state, routes=routes,
        world_position=lambda _: (1, where), navigate=navigate, nav=Mock(),
        driver=driver, log=Mock()) is False
    navigate.assert_not_called()
    assert terrain.entrance.guid == 'near'
    assert terrain.entrance.offered == [where.position]
