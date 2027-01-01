"""The operator 20261230: 'he kept pulling multiple enemies and dying. he wasnt using frost nova, cone of cold,
or blizzard'. Three Grimtotem at once killed him five times (live 20261230-205519)."""
from itertools import count
from types import SimpleNamespace as NS

import pytest

from test_three_at_once import scene
from wotlkbuddy.combat import area_burst as area, crowd_control as cc, mage_tactics
from wotlkbuddy.combat.mob_roles import holds_nova_for_casts
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import interaction, isolation, lost_fights
from wotlkbuddy.questing.encounter import Enemy

STOMPER, GEOMANCER, WARD = 10759, 10760, 3560


def mob(guid, entry, x, on_him=True, health=680, y=0.):
    return Enemy(guid, entry, guid, Vec3(x, y, 0), 26, 'normal', health, on_him=on_him)


def beats(enemies, n=6, **scene_options):
    state, driver, said, world = scene(enemies, **{'level': 31, **scene_options})
    clock, spent = count(100, 1.6), []
    for _ in range(n):
        t = next(clock)
        area.area_burst(state(), driver=driver, fresh=state, log=lambda _: None, now=lambda: t)
        spent.append(area.spent(driver))
        world.busy = 1400
    return said, spent


def test_two_beside_him_get_a_cone_and_then_explosions_every_beat():
    said, spent = beats((mob('rock', STOMPER, 5), mob('geo', GEOMANCER, 4)))
    assert said == ['/cast Cone of Cold']+['/cast Arcane Explosion']*5 and all(spent)


@pytest.mark.parametrize('others', [
    (), (mob('geo', GEOMANCER, 25),),                                       # one alone, or the other far off
    (mob('geo', GEOMANCER, -4), mob('idle', STOMPER, 8, False))])           # a third would wake up
def test_no_explosion_for_one_or_beside_one_that_sleeps(others):
    assert beats((mob('rock', STOMPER, 5), *others))[0] == []


def test_a_ward_beside_them_is_no_reason_to_hold_it():
    said, _ = beats((mob('rock', STOMPER, 5), mob('geo', GEOMANCER, -4), mob('ward', WARD, 3, False, health=5)), 2)
    assert said == ['/cast Arcane Explosion']*2


def test_below_thirty_it_takes_three():
    two = (mob('rock', STOMPER, 5), mob('geo', GEOMANCER, -4))
    assert beats(two, 2, level=25)[0] == []
    assert beats((*two, mob('c', STOMPER, 0, y=5.)), 2, level=25)[0] == ['/cast Arcane Explosion']*2


def test_one_he_has_not_learned_is_dropped():
    said, spent = beats((mob('rock', STOMPER, 5), mob('geo', GEOMANCER, -4)), works=False)
    assert said == ['/cast Arcane Explosion']*area.UNKNOWN_AFTER and not any(spent)


def test_the_beat_ends_with_the_area_spell_and_nothing_is_sheeped(monkeypatch):
    state, driver, said, _ = scene((mob('rock', GEOMANCER, 5), mob('geo', GEOMANCER, -4)), level=31)
    for name in ('reactive_control', 'frost_kite', 'blink_past'):
        monkeypatch.setattr(mage_tactics, name, lambda *a, **k: pytest.fail('one more thing in the same beat'))
    monkeypatch.setattr('wotlkbuddy.combat.counterspell.counter_heal', lambda s, **_: (s, False))
    mage_tactics.reactive_control_and_kite(state(), driver=driver, fresh=state, log=lambda _: None)
    assert said == ['/cast Arcane Explosion']
    from wotlkbuddy.questing.defense import _can_continue_defense
    assert not _can_continue_defense(state(), 'rock', driver) and _can_continue_defense(state(), 'rock', driver)


def test_it_may_be_typed():
    from pathlib import Path
    assert "'/cast Arcane Explosion'" in Path(interaction.__file__).read_text()


def test_a_fighter_with_a_healing_ward_is_rooted_and_not_sheeped_when_hurt():
    assert not holds_nova_for_casts(STOMPER) and holds_nova_for_casts(GEOMANCER)
    assert not cc.control_worthy(NS(health=392, max_health=684, entry_id=STOMPER))
    assert cc.control_worthy(NS(health=680, max_health=684, entry_id=STOMPER))


def test_those_who_killed_him_together_count_as_one_pull(monkeypatch):
    monkeypatch.setattr(lost_fights, '_RECENT', [])
    monkeypatch.setattr(lost_fights, '_PACKS', {})
    camp = [mob(g, STOMPER, x, False) for g, x in (('a', 25), ('b', 44), ('c', 44.5))]
    player = NS(guid='me', level=31, health=688, max_health=688)

    def coming(level=31):
        return isolation.forecast(camp[0], camp, Vec3(0, 0, 0), player=NS(**{**vars(player), 'level': level}),
                                  driver=NS(), map_id=1).joiners
    assert not coming()
    for g in 'abc':
        lost_fights.note_attacker('me', STOMPER, 26, now=lambda: 10., guid=g)
    said = []
    lost_fights.record_death('me', 31, said.append, now=lambda: 20.)
    assert {m.guid for m in coming()} == {'b', 'c'} and said
    camp.pop()                                      # one of them is dead since
    assert {m.guid for m in coming()} == {'b'}
    assert not coming(32)                           # a new level, a new try
    camp[1] = mob('b', STOMPER, 47, False)          # it walks on: now they are two pulls
    assert not coming()


def test_who_came_uncounted_is_written_down():
    said, stood = [], {'a': Vec3(25, 0, 0), 'b': Vec3(42, 0, 0)}
    driver = NS(pulled=('a', {'a'}, stood))
    cc.uncounted([mob('a', STOMPER, 5), mob('b', STOMPER, 9)], driver, said.append)
    assert said == ['Came along uncounted: b 17y from the one he pulled']
