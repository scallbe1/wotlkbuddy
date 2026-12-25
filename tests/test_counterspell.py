"""Stop a heal while it is being cast (the operator 20261225; live 20261225-203901: 354 health back to 635)."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat.counterspell import counter_heal, heal_to_stop
from wotlkbuddy.combat.ground_fire import FireHit, watch_cast
from wotlkbuddy.combat.mob_roles import is_heal
from wotlkbuddy.live.codec import TelemetryError, parse_target_cast


def fight(cast=('Healing Wave', 2600, True), *, mine=0, cooldown=0, target='shaman'):
    return NS(truncated=False, player=NS(guid='me', dead=False, in_combat=True, target_guid=target),
              actionbar_page=1, combat_target=NS(dead=False), target_cast=cast, ui_error=None,
              current_cast_remaining_ms=mine, fireball_cast_remaining_ms=None, flamestrike_hit=0,
              action_spells=(NS(name='Counterspell', usable=True, in_range=True, cooldown_ms=cooldown, key='1', slot=1),))


def test_what_is_a_heal():
    assert all(map(is_heal, ('Healing Wave', 'Heal', 'Flash Heal', 'Holy Light', 'Chain Heal', 'Dark Mending')))
    assert not any(map(is_heal, ('Lightning Bolt', 'Healing Ward', 'Healing Stream Totem', 'Frostbolt')))


@pytest.mark.parametrize('state, stops', [
    (fight(), True),
    (fight(('Lightning Bolt', 2600, True)), False),     # kept for the heal
    (fight(('Healing Wave', 2600, False)), False),      # cannot be interrupted
    (fight(('Healing Wave', 200, True)), False),        # too late
    (fight(cooldown=9000), False),
    (fight(None), False),
    (fight(mine=3300), True),                           # his Fireball would land after the heal
    (fight(mine=900), False),                           # that one lands first; then he stops it
    (fight(('Healing Wave', 600, True), mine=3300), False),
])
def test_when_he_stops_it(state, stops):
    assert (heal_to_stop(state) is not None) is stops


class Driver:
    def __init__(self):
        self.did = []

    def chat(self, command):
        self.did.append(command)

    def cast_counterspell(self, state):
        assert not state.current_cast_remaining_ms
        self.did.append('Counterspell')

    def fresh(self, state, delay=.1):
        return fight(None if 'Counterspell' in self.did else ('Healing Wave', 1900, True),
                     mine=0 if '/stopcasting' in self.did else 3000)


def test_he_drops_his_own_cast_first_and_only_when_he_has_one():
    driver, said = Driver(), []
    state, done = counter_heal(fight(mine=3000), driver=driver, fresh=driver.fresh, log=said.append)
    assert done and driver.did == ['/stopcasting', 'Counterspell'] and 'stopped' in said[-1]
    driver = Driver()
    assert counter_heal(fight(), driver=driver, fresh=driver.fresh, log=said.append)[1]
    assert driver.did == ['Counterspell']


def test_he_sees_the_heal_while_his_own_fireball_is_still_being_cast(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.combat.ground_fire.keep_facing', lambda s, d: None)
    driver = Driver()
    with pytest.raises(FireHit):
        watch_cast(driver.fresh, driver)(fight(None, mine=3400), 3.)
    assert driver.did == ['/stopcasting', 'Counterspell']


def test_the_row_from_the_addon():
    assert parse_target_cast(['TC', 'Healing Wave', '2600', '1'], None) == ('Healing Wave', 2600, True)
    for bad in (['TC', 'Healing Wave', '2600'], ['TC', '', '2600', '1'], ['TC', 'Healing Wave', 'x', '1']):
        with pytest.raises(TelemetryError):
            parse_target_cast(bad, None)
    with pytest.raises(TelemetryError):
        parse_target_cast(['TC', 'Heal', '1', '1'], ('Heal', 1, True))
