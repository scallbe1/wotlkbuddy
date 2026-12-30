"""Live 20261228-031238 and -032016: the tower of Northwatch Hold, and Kruban Darkblade."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import entrance_model as M
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.hunt_terrain import HuntTerrain
from wotlkbuddy.questing.threat_scan import corridor_pack_gate, next_steps


def climb(monkeypatch, *, onward):
    """Steps he takes towards a captain 60 stages up before he gives up (at most 40 tried)."""
    at = [Vec3(0, 0, 0)]
    where = lambda: NS(map_id=1, position=at[0], x=at[0].x, y=at[0].y, z=at[0].z)
    memory = M.EntranceMemory(1, 3393, 'fairmount', Vec3(300, 0, 0))
    terrain = HuntTerrain(entrance=memory)
    state = NS(player=NS(guid='me', in_combat=False), combat_target=None)

    def walk(s, point, *, approach_path):
        at[0] = point
        return s
    monkeypatch.setattr(M, 'choose_route', lambda nav, w, m, check, **_: (
        w.position, Vec3(w.position.x+5 if onward or not w.position.x else 0, 0, 0), m.target))
    for step in range(40):
        try:
            M.move_entrance(terrain, memory, state, where(), routes=NS(force_spawn_search=False),
                            world_position=lambda s: (1, where()), navigate=walk, nav=None, driver=NS(),
                            awareness=NS(capture=lambda: state, _guard=lambda *_: None), log=lambda _: None)
        except EncounterRouteUnavailable:
            return step
    return 40


def test_a_climb_that_gets_on_is_not_counted_out(monkeypatch):
    assert climb(monkeypatch, onward=True) == 40


def test_to_and_fro_still_ends(monkeypatch):
    assert climb(monkeypatch, onward=False) <= M.IDLE_STEPS+2


@pytest.mark.parametrize('height,stops', [(9., False), (1., True)])
def test_guards_on_other_floors_are_no_pack_round_the_bend(height, stops):
    guards = tuple(NS(guid=f'g{i}', entry=3385, position=Vec3(10, i, height)) for i in range(4))
    look = dict(awareness=NS(), assess=None, enemies=guards, unknown=(), origin=Vec3(0, 0, 0), crowd_limit=1,
                weak=False, driver=NS(), pack_positions=[g.position for g in guards], detection_yards=35,
                ahead=[Vec3(5, 0, 0), Vec3(10, 0, 1)])
    behind = [(12., g.guid) for g in guards]
    if stops:
        with pytest.raises(LiveControlError, match='possible pack'):
            corridor_pack_gate([], behind, **look)
    else:
        assert corridor_pack_gate([], behind, **look) == ([], 0)


@pytest.mark.parametrize('level,near,stops', [(16, False, False), (16, True, True), (25, False, True)])
def test_marines_who_cannot_notice_him_do_not_hold_him_on_the_stairs(level, near, stops):
    from wotlkbuddy.questing.encounter import Enemy
    marines = tuple(Enemy(f'g{i}', 3385, 'Theramore Marine', Vec3(9. if near else 22., i, 0), level, 'normal', 356)
                    for i in range(4))
    look = dict(awareness=NS(), assess=lambda *_: None, enemies=marines, unknown=(), origin=Vec3(0, 0, 0),
                crowd_limit=1, weak=False, driver=NS(), pack_positions=[m.position for m in marines],
                detection_yards=35, ahead=[Vec3(5, 0, 0)], player=NS(level=27, health=642, max_health=642))
    behind = [(m.position.x, m.guid) for m in marines]
    if stops:
        with pytest.raises(LiveControlError):
            corridor_pack_gate([], behind, **look)
    else:
        assert corridor_pack_gate([], behind, **look) == ([], 0)


def test_only_the_next_steps_count_as_ahead():
    path = [Vec3(5, 0, 0), Vec3(12, 0, 0), Vec3(20, 0, 0)]
    assert next_steps(Vec3(0, 0, 0), path) == path[:2] and next_steps(Vec3(0, 0, 0), path[2:]) == path[2:]


def test_nobody_who_comes_only_with_the_faire_is_waited_for():
    from wotlkbuddy.questing.quest_items import CHECKOUT_CATALOG
    from wotlkbuddy.questing.realm_quest_catalog import load_realm_catalog, only_during_an_event
    if not CHECKOUT_CATALOG.is_file():
        pytest.skip('realm catalog not present')
    quests = load_realm_catalog(CHECKOUT_CATALOG).records
    assert only_during_an_event(quests[7926])               # The Darkmoon Faire, from Kruban Darkblade
    assert not any(only_during_an_event(quests[q]) for q in (24, 891, 898, 899, 4921, 1455))


def test_the_same_climb_again_is_a_climb_that_gets_on():
    memory = M.EntranceMemory(1, 3393, 'fairmount', Vec3(300, 0, 0))
    stairs = [Vec3(0, 0, 4.*i) for i in range(26)]
    for _ in range(2):
        for a, b in zip(stairs, stairs[1:]):
            memory.steps += 1
            assert memory.steps < M.IDLE_STEPS
            memory.confirm(a, b)


def soldiers(*rows):
    from wotlkbuddy.questing.encounter import Enemy
    return tuple(Enemy(f'g{i}', entry, 'x', Vec3(20, i, 0), level, 'normal', health)
                 for i, (entry, level, health) in enumerate(rows))


FAIRMOUNT, MARINE, PRESERVER = (3393, 20, 484), (3385, 16, 356), (3386, 16, 325)
ARCHER, THORNS = (3258, 17, 386), (3261, 19, 404)        # Bristleback Hunter and Thornweaver


@pytest.mark.parametrize('level,rows,limit', [
    (27, (FAIRMOUNT, MARINE, PRESERVER), 3), (27, (FAIRMOUNT, PRESERVER, PRESERVER), 2),
    (25, (MARINE, MARINE, PRESERVER), 2), (27, (ARCHER, ARCHER, ARCHER), 2), (27, (ARCHER, ARCHER, THORNS), 2),
    (27, (ARCHER, THORNS, THORNS), 3)])
def test_three_far_below_him_with_one_healer_are_a_fight_he_takes(level, rows, limit):
    from wotlkbuddy.questing import fight_verdict as V
    player, group = NS(level=level, health=642, max_health=642), soldiers(*rows)
    assert V.fight_limit(player, group) == limit and V.fits(player, group) is (limit == 3)
    if limit == 3:
        assert V.needs(player, group) == (.90, .80)


@pytest.mark.parametrize('levels,stops', [((28, 29), False), ((28, 30), True), ((28, None), True)])
def test_two_below_his_level_round_the_bend_do_not_stop_the_climb(levels, stops):
    from wotlkbuddy.questing.encounter import Enemy
    guards = tuple(Enemy(f'g{i}', 3833, 'Guard', Vec3(9., i, 0), level, 'normal', 700) for i, level in enumerate(levels))
    look = dict(awareness=NS(), assess=lambda *_: None, enemies=guards, unknown=(), origin=Vec3(0, 0, 0),
                crowd_limit=1, weak=False, driver=NS(), pack_positions=[g.position for g in guards],
                detection_yards=35, ahead=[Vec3(5, 0, 0)], player=NS(level=30, health=665, max_health=665))
    behind = [(9., g.guid) for g in guards]
    if stops:
        with pytest.raises(LiveControlError):
            corridor_pack_gate([], behind, **look)
    else:
        assert corridor_pack_gate([], behind, **look) == ([], 2)
