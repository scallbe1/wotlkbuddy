"""Live 20261224-153339: he hunted Farmer Ray under the name of 'Hillsbrad Farmhand'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.questing import kill_order
from wotlkbuddy.questing.combat import next_kill_objective
from wotlkbuddy.questing.profile import ObjectiveSpec, QuestSpec

GETZ, RAY, FARMER, FARMHAND = 2403, 232, 2266, 2360


@pytest.fixture(autouse=True)
def nobody_put_off(monkeypatch):
    monkeypatch.setattr(kill_order, '_put_off', {})


def battle(*rows):
    spec = QuestSpec(527, 'Battle of Hillsbrad', tuple(
        ObjectiveSpec('KillMob', entry, count, (), ()) for entry, count in
        ((GETZ, 1), (RAY, 1), (FARMER, 6), (FARMHAND, 6))))
    journal = QuestRecord(527, 24, False, 'Battle of Hillsbrad', tuple(
        QuestObjective(i, done, 'monster', f'{name} slain: {n}') for i, (name, n, done) in enumerate(rows, 1)))
    return NS(quests=(spec,)), NS(quests=(journal,), player=NS(level=25))


def target(*rows):
    objective, row = next_kill_objective(*battle(*rows), 527)
    return objective.entry, row.description


def test_each_kill_goes_with_its_own_journal_row():
    farmhand = ('Hillsbrad Farmhand', '4/6', False)
    assert target(('Hillsbrad Farmer', '6/6', True), farmhand, ('Farmer Ray', '1/1', True),
                  ('Farmer Getz', '1/1', True)) == (FARMHAND, 'Hillsbrad Farmhand slain: 4/6')
    assert target(('Hillsbrad Farmer', '6/6', True), farmhand, ('Farmer Ray', '0/1', False),
                  ('Farmer Getz', '1/1', True)) == (RAY, 'Farmer Ray slain: 0/1')


def test_a_kill_he_cannot_get_at_lets_the_others_go_first():
    rows = (('Hillsbrad Farmer', '6/6', True), ('Hillsbrad Farmhand', '4/6', False),
            ('Farmer Ray', '0/1', False), ('Farmer Getz', '1/1', True))
    kill_order.put_off(RAY)
    assert target(*rows)[0] == FARMHAND
    kill_order.put_off(FARMHAND)
    assert target(*rows)[0] == RAY             # all put off: the first again


def test_names_the_realm_does_not_know_keep_their_place():
    assert target(('Somebody', '1/1', True), ('Somebody Else', '0/1', False),
                  ('A Third', '0/6', False), ('A Fourth', '0/6', False))[0] == RAY


def test_turned_back_from_one_spot_three_times_is_enough(monkeypatch):
    from wotlkbuddy.questing import entrance_model as em
    memory = em.EntranceMemory(0, RAY, 'ray', Vec3(30, 0, 0))
    here = NS(position=Vec3(0, 0, 0))
    for _ in range(3):
        em.turned_back(memory, here, Vec3(9, 0, 0), here.position, lambda _: None)
    assert memory.turned_back == 3 and memory.avoidance_edges()
    with pytest.raises(em.EncounterRouteUnavailable, match='other kills'):
        em.move_entrance(NS(suspend_entrance=lambda: None), memory, None, None, routes=None, world_position=None,
                         navigate=None, nav=None, driver=None, awareness=None, log=None)
    assert RAY in kill_order._put_off and memory.turned_back == 0
    em.turned_back(memory, NS(position=Vec3(5, 0, 0)), Vec3(9, 0, 0), here.position, lambda _: None)
    assert memory.turned_back == 0
