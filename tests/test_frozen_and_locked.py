"""The operator 20261224: Frost gets locked, Frostbolt can freeze them, and Blink away then."""
from types import SimpleNamespace as NS

import pytest

from test_frost_nova_kiting import Arena
from wotlkbuddy.combat import ground_fire
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.defense import locked_out, settle_previous_cast


class Frozen(Arena):
    """A Frostbolt of his froze the attacker four yards from him."""
    def state(self):
        state = super().state()
        state.target_auras = ('Frostbolt', 'Frostbite')
        return state

    def survey(self, state, where, probe=False):
        other = NS(guid='other', entry=1505, position=Vec3(-4, 0, 0))
        held = NS(guid='attacker', entry=1504, position=Vec3(4, 0, 0))
        return state, (held, other) if self.extra else (held,), ()


def test_he_backs_out_of_reach_of_a_frozen_attacker_and_keeps_frost_nova():
    arena = Frozen()
    arena.run()
    assert arena.commands == ['down', 'up'] and arena.x == -2


def test_with_another_attacker_beside_him_steps_back_gain_nothing():
    arena = Frozen(extra=True)
    arena.run()
    assert arena.commands == []


def bolts(frost_ms, fire_ms=0):
    return NS(player=NS(target_guid='t', guid='me'), combat_target=NS(entry_id=2268, dead=False, health=500),
              action_spells=(NS(name='Frostbolt', cooldown_ms=frost_ms), NS(name='Fireball', cooldown_ms=fire_ms)))


def test_a_locked_school_is_no_miss_and_the_other_bolt_is_named():
    said = []
    assert settle_previous_cast(bolts(5400), ('t', 2268, 500, 'Frostbolt'), 1, log=said.append) == 1
    assert 'Fireball until then' in said[0]
    assert not locked_out(bolts(1400, 1400), 'Frostbolt')        # the global cooldown


def test_with_frost_locked_he_casts_fireball():
    from wotlkbuddy.combat.rotation import Ability, CombatContext, choose_ability
    from wotlkbuddy.combat.mage_profile import MAGE
    from wotlkbuddy.combat.runtime import harder_bolt_first
    ready = [Ability(3140, 'Fireball', '2', 0, in_range=True), Ability(7322, 'Frostbolt', '5', 5400, in_range=True)]
    context = CombatContext('MAGE', 1., 900, 1., 1., True, True, True, False)
    assert choose_ability(harder_bolt_first(MAGE.rotation, ready, 23), ready, context).name == 'Fireball'


@pytest.mark.parametrize('shows_at,ends_at,expected', [(.5, 2.3, 2.3), (None, None, 1.)])
def test_a_cast_bar_that_shows_late_is_not_a_finished_cast(monkeypatch, shows_at, ends_at, expected):
    clock = [0.]
    monkeypatch.setattr(ground_fire, 'monotonic', lambda: clock[0])

    def frame():
        casting = shows_at is not None and shows_at <= clock[0] < ends_at
        return NS(flamestrike_hit=0, ui_error=None, player=NS(in_combat=True, dead=False),
                  current_cast_remaining_ms=900 if casting else None, fireball_cast_remaining_ms=None)

    def fresh(state, delay):
        clock[0] += delay
        return frame()
    ground_fire.watch_cast(fresh, NS())(frame(), 3.)
    assert expected <= clock[0] <= expected+.45
