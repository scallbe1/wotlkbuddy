"""The operator 20261227: 'if he is out of good potions I would expect him to travel to gather herbs'."""
from types import SimpleNamespace as NS

import pytest
from test_herbs_on_the_way import SKILLED
from test_professions import Field, row
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.professions import catalog, gather
from wotlkbuddy.professions.catalog import BRIARTHORN, BRUISEWEED, PEACEBLOOM, SILVERLEAF

LESSER = catalog.LESSER.item


def test_the_herbs_for_a_stack_of_good_potions():
    assert catalog.stack_herbs(row(**SKILLED)) == {BRIARTHORN: 20}
    assert catalog.stack_herbs(row(**{**SKILLED, 'minor': 6})) == {BRIARTHORN: 6}
    assert catalog.stack_herbs(row(**{**SKILLED, 'minor': 0})) == {SILVERLEAF: 20, PEACEBLOOM: 20}
    assert catalog.stack_herbs(row(**SKILLED, lesser=20)) == {}
    healer = row(**{**SKILLED, 'herb': 105, 'alchemy': 112, 'recipes': 7}, lesser=5)
    assert catalog.stack_herbs(healer) == {BRIARTHORN: 15, BRUISEWEED: 15}


@pytest.fixture
def field(monkeypatch):
    f = Field(row(**SKILLED), monkeypatch)
    f.position, f.memory = Vec3(474, 1534, 132), {}

    def brew(s, **_):
        held = dict(f.row.held)
        n = min(held.get(BRIARTHORN, 0), held[118])
        held.update({BRIARTHORN: held.get(BRIARTHORN, 0)-n, 118: held[118]-n, LESSER: held.get(LESSER, 0)+n})
        f.row = f.row._replace(held=held)
        return f.cap()
    monkeypatch.setattr(gather, 'brew_at_safe_stop', brew)
    monkeypatch.setattr('wotlkbuddy.questing.fight_verdict.healing_potions', lambda s: f.row.held.get(LESSER, 0))
    monkeypatch.setattr('wotlkbuddy.questing.quest_batching.ready_receivers', lambda *a: {})
    monkeypatch.setattr(gather, 'monotonic', lambda: f.clock)
    monkeypatch.setattr(gather.run_trip, '__kwdefaults__', {**gather.run_trip.__kwdefaults__, 'now': lambda: f.clock})
    f.driver.set_priority_status = lambda *a, **k: None
    monkeypatch.setattr(gather, 'rested', lambda s, **_: s)
    f.cycle = lambda: gather.out_of_potions(f.cap(), f.memory) and gather.potion_trip(
        f.g, NS(errands=lambda: False), None, None, state=f.cap(), memory=f.memory)
    f.brew = brew
    return f


def test_he_goes_for_a_stack_and_not_only_for_the_first_potion(field):
    cycles = 0
    while field.cycle():
        cycles += 1
        field.brew(None)            # each cycle starts with brewing what he has
        assert cycles < 20
    assert field.row.held[LESSER] >= 20 and not gather.out_of_potions(field.cap(), field.memory)
    assert sum('none left that heals enough' in line for line in field.logs) == 1


def test_with_a_good_potion_left_he_quests_on(field):
    field.row.held[LESSER] = 1
    assert not field.cycle() and not field.picked


def test_when_no_spot_has_any_he_quests_for_a_while(field):
    field.up = lambda i: False
    field.g.attempt = lambda key, *_: field.g.empty.__setitem__(key[1], field.clock) or True
    while field.cycle():
        pass
    assert not gather.out_of_potions(field.cap(), field.memory)
    field.clock += gather.AROUND_SECONDS+1
    assert gather.out_of_potions(field.cap(), field.memory)
