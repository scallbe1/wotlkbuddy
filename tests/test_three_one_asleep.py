"""Live 20270102-045825: a caster and two fighters in the only way through a cave, thirteen minutes before them."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat.mob_roles import holds_nova_for_casts
from wotlkbuddy.questing import fight_verdict as F

GEOMANCER, KEEPER, POUNDER = 11917, 11915, 11918


def mob(guid, entry, level=17, health=330):
    return NS(guid=guid, entry=entry, name=guid, level=level, health=health, classification='normal')


def me(level=21, *, sheep=0, nova=0, monkeypatch=None, potions=5):
    monkeypatch.setattr(F, 'healing_potions', lambda state: potions)
    return NS(player=NS(level=level, max_health=422, health=422, guid='me'), resources=NS(mana=1125, max_mana=1125),
              action_spells=(NS(name='Polymorph', cooldown_ms=sheep), NS(name='Frost Nova', cooldown_ms=nova)))


TRIO = (mob('a', GEOMANCER), mob('b', KEEPER, health=350), mob('c', KEEPER, 16, 325))


def test_one_that_only_shocks_is_rooted_like_any_fighter():
    assert not holds_nova_for_casts(KEEPER) and holds_nova_for_casts(GEOMANCER)


def test_three_are_taken_with_the_caster_asleep(monkeypatch):
    state = me(monkeypatch=monkeypatch)
    assert F.limit_now(state, TRIO) == 3 and F.bars(state, TRIO) == (.95, .90)
    assert not F.fits(state.player, TRIO)       # but never walked into


@pytest.mark.parametrize('change', [dict(sheep=1), dict(nova=9000), dict(potions=0), dict(level=19)])
def test_not_without_what_it_takes(monkeypatch, change):
    assert F.limit_now(me(monkeypatch=monkeypatch, **change), TRIO) < 3


@pytest.mark.parametrize('group', [
    (mob('a', GEOMANCER), mob('b', GEOMANCER), mob('c', KEEPER)),           # two that cast
    (mob('a', GEOMANCER), mob('b', KEEPER, 20), mob('c', KEEPER)),          # one nearly his level
    (*TRIO, mob('d', POUNDER)),
])
def test_nor_any_other_three(monkeypatch, group):
    assert F.limit_now(me(monkeypatch=monkeypatch), group) < 3
