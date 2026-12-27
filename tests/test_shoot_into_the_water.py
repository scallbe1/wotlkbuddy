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


def pick(rows, selected, **row_changes):
    """What he ends up with when the client answers every selection with `selected`."""
    acquired = Mock(side_effect=lambda s, guid, entry: state(selected))
    d = driver()
    d.awareness = NS(read=lambda *_: rows, acquire=acquired)
    logs = []
    s = acquire_hunt_target(state(''), driver=d, spec=NS(sources=()), allowed_sources=(3917,),
                            unhittable_guids={'tried'}, force_spawn_search=False,
                            world_position=lambda _: (1, WHERE), fresh=lambda _: state(''), log=logs.append,
                            creature_entry_from_guid=lambda _: 3917, nav=NO_WAY_DOWN)
    return s.player.target_guid, acquired.call_count, logs


def elemental(guid, x, level=24):
    return NS(guid=guid, entry=3917, position=Vec3(x, -1234.5, 75.), health=600, level=level)


def test_another_of_the_same_kind_is_as_good_as_the_planned_one():
    """Live 20261227-001248: 13 elementals selected and dropped again, one killed in four minutes."""
    near, far = elemental('near', 1905.), elemental('far', 1885.)
    guid, tries, logs = pick([near, far], 'near')
    assert (guid, tries) == ('near', 1)
    assert any('Object-selected quest creature 3917 near' in line for line in logs)


def test_not_one_he_already_failed_on_and_a_stronger_one_only_in_its_turn():
    assert pick([elemental('tried', 1905.), elemental('far', 1885.)], 'tried')[0] == ''
    guid, tries, _ = pick([elemental('strong', 1905., level=28), elemental('far', 1885.)], 'strong')
    assert (guid, tries) == ('strong', 2)


def test_a_spawn_on_the_lake_bed_is_searched_from_above(monkeypatch):
    from wotlkbuddy.questing import camp_access, hearth_travel, hunt_retry
    from wotlkbuddy.questing.worlddata import Spawn
    monkeypatch.setattr(hearth_travel, 'consider_hearth', lambda s, w, *_, **__: (s, w))
    monkeypatch.setattr(camp_access, 'recover_camp_access', lambda *_, **__: pytest.fail('looked for a way down'))
    surface = NS(find_path=lambda _, a, b: [a, b], nearest_point=lambda _, p: p)
    went, routes = [], HuntRouteState()
    goal = Spawn(3917, 1, 1930.4, -1241.9, 58.4)
    swim = state('')
    hunt_retry.run_spawn_route(
        swim, routes=routes, goal=goal, nearby=[goal], world=WHERE, reference_only=False, remote_camp=False,
        allowed_sources=(3917,), driver=NS(awareness=True), nav=surface, now=lambda: 0, rest=Mock(),
        fresh=Mock(), clear_remaining_aggro=Mock(), navigate=lambda s, p, **_: went.append(p) or swim,
        capture=lambda: swim, guard=Mock(), world_position=lambda _: (1, WHERE), pid=1,
        drain_travel_corpses=lambda s: s, log=Mock())
    assert went and went[0].z == pytest.approx(HERE.z)
    assert (1930, -1242, 58) in routes.recently_visited


def test_no_long_rest_in_the_water(monkeypatch):
    from wotlkbuddy.questing import sustain
    from wotlkbuddy.questing.hunt_telemetry import HuntTelemetry
    goals = []

    def supplies(**kw):
        goals.append((kw['health_goal'], kw['mana_goal']))
        return NS(resources=None)
    monkeypatch.setattr(sustain, 'maintain_mage_supplies', supplies)
    me = NS(driver=NS(), capture=Mock(), sleep=Mock(), log=Mock())
    for swimming in (True, False):
        HuntTelemetry.rest(me, state('', swimming), full=True)
    assert goals == [(.70, .45), (.98, .95)]
