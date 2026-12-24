"""Live 20261218-204542: healer fight aborted, walked on at low mana, face-pulled."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.defense import settle_previous_cast
from wotlkbuddy.questing.safe_rest import camp_ready


def target_state(entry, health):
    return NS(player=NS(target_guid='g'), combat_target=NS(
        entry_id=entry, dead=False, health=health, attackable=True, attacks_player=False))


def test_a_healer_healing_back_does_not_abort_the_fight_after_two_casts():
    logs = []
    misses = 0
    for _ in range(3):
        misses = settle_previous_cast(target_state(1538, 152), ('g', 1538, 152, 'Frostbolt'),
                                      misses, log=logs.append)
    assert misses == 3 and any('healed it back' in line for line in logs)


def test_a_non_healer_still_aborts_after_two_casts_without_damage():
    from wotlkbuddy.questing.defense import CombatInterrupted
    misses = settle_previous_cast(target_state(1540, 150), ('g', 1540, 150, 'Fireball'), 0, log=print)
    with pytest.raises(CombatInterrupted):
        settle_previous_cast(target_state(1540, 150), ('g', 1540, 150, 'Fireball'), misses, log=print)


def driver_near(*positions):
    rows = [NS(position=p, health=100, entry=1538, faction_template=67) for p in positions]
    return NS(rest_location=lambda: (None, NS(position=Vec3(0, 0, 0), map_id=0)),
              rest_threats=lambda state, center, radius: rows)


def player(health, mana):
    return NS(player=NS(health=health, max_health=222, race=5), resources=NS(mana=mana, max_mana=591))


def test_low_mana_near_a_live_hostile_is_not_ready_to_move_on(monkeypatch):
    import wotlkbuddy.live.world_position as wp
    monkeypatch.setattr(wp, 'passive_creature', lambda m, race_token=None: False)
    monkeypatch.setattr(wp, 'observed_race_token', lambda state: 'Scourge')
    logs = []
    assert not camp_ready(driver_near(Vec3(30, 0, 0)), player(222, 171), logs.append)
    assert 'resting to 80% health / 65% mana' in logs[0]   # the one fight table (level unknown)
    assert camp_ready(driver_near(Vec3(30, 0, 0)), player(222, 500), logs.append)


def test_with_nothing_around_the_old_mana_rules_apply(monkeypatch):
    import wotlkbuddy.live.world_position as wp
    monkeypatch.setattr(wp, 'passive_creature', lambda m, race_token=None: False)
    monkeypatch.setattr(wp, 'observed_race_token', lambda state: 'Scourge')
    assert camp_ready(driver_near(), player(222, 171), print)
