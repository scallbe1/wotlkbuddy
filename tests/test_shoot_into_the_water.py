"""Enemies on a lake bed are shot from the surface (live 20261226-233720, Befouled Water Elementals)."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.entrance_model import EntranceMemory, advance_entrance
from wotlkbuddy.questing.hunt_engagement import prepare_engagement
from wotlkbuddy.questing.hunt_height_staging import firing_spot
from wotlkbuddy.questing.hunt_retry import HuntRouteState
from wotlkbuddy.questing.hunt_targeting import acquire_hunt_target
from wotlkbuddy.questing.hunt_terrain import HuntTerrain

HERE, BED = Vec3(1910.0, -1244.5, 88.23), Vec3(1896.9, -1234.5, 70.5)     # where he swam circles
WHERE = NS(map_id=1, position=HERE, x=HERE.x, y=HERE.y, z=HERE.z)
MOB = NS(guid='mob', entry=3917, position=BED, health=623)
NO_WAY_DOWN = NS(find_path=lambda *_: None, nearest_point=lambda _, p: p)


def state(guid='mob', swimming=True, in_range=True):
    target = NS(entry_id=3917, attackable=True, dead=False, reaction=2, fireball_in_range=in_range)
    return NS(player=NS(guid='me', target_guid=guid, in_combat=False, level=25), swimming=swimming,
              combat_target=target if guid else None)


def driver():
    return NS(chat=Mock(), assess_pull=None, active_quest_entries=(3917,),
              awareness=NS(read=lambda *_: [MOB], _guard=Mock(), acquire=lambda s, guid, entry: state(guid, s.swimming)))


@pytest.mark.parametrize('swimming,picked', [(True, 'mob'), (False, '')])
def test_the_one_on_the_bed_is_picked_only_while_he_swims(swimming, picked):
    s = acquire_hunt_target(state('', swimming), driver=driver(), spec=NS(sources=()), allowed_sources=(3917,),
                            unhittable_guids=set(), force_spawn_search=False,
                            world_position=lambda _: (1, WHERE), fresh=lambda s: s, log=Mock(),
                            creature_entry_from_guid=lambda _: 3917, nav=NO_WAY_DOWN)
    assert s.player.target_guid == picked


def prepare(s, navigate=None):
    return prepare_engagement(s, 3917, routes=HuntRouteState(), allowed_sources=(3917,), unhittable_guids=set(),
                              unhittable_positions=[], target_xyz=lambda _: BED, world_position=lambda _: (1, WHERE),
                              driver=driver(), navigate=navigate, capture=Mock(), guard=Mock(),
                              clear_remaining_aggro=Mock(), fresh=lambda s: s, now=lambda: 0, log=Mock(),
                              nav=NO_WAY_DOWN)[-1]


def test_in_range_he_shoots_from_where_he_floats():
    assert prepare(state()) == 'attack'
    assert prepare(state(swimming=False)) == 'search'


def test_out_of_range_he_swims_closer_on_the_surface():
    went = []
    assert prepare(state(in_range=False), lambda s, p: went.append(p) or state()) == 'attack'
    assert went[0].z == HERE.z and went[0].distance_to(BED) <= 28.01
    far = NS(position=Vec3(1960, -1234.5, 88.23))
    assert firing_spot(state(), far, BED, True).distance_to(BED) == pytest.approx(28)
    ashore = firing_spot(state(swimming=False), far, BED, True)
    assert ashore.z == BED.z and ashore.distance_to(BED) == 32


def test_he_looks_for_no_way_down_into_a_lake():
    terrain = HuntTerrain()
    terrain.entrance = EntranceMemory(1, 3917, 'mob', BED)
    kw = dict(routes=HuntRouteState(), world_position=lambda _: (1, WHERE), navigate=Mock(), nav=NO_WAY_DOWN,
              driver=driver(), log=Mock())
    assert advance_entrance(terrain, state(''), **kw) is None
    assert terrain.entrance is None
    kw['navigate'].assert_not_called()
