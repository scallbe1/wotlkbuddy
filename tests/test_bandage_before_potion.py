"""Frost Nova, back up and bandage before a potion (the operator 20261225, live 20261225-133830)."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from test_frost_nova_kiting import Arena
from wotlkbuddy.combat import consumables, mage_tactics
from wotlkbuddy.combat.frost_kite import frost_kite
from wotlkbuddy.game.types import Vec3

BEAR = 2356


class Bear(Arena):
    """One level 26 bear on a level 24 mage, bandages and a potion in the bags."""

    def __init__(self, health, *, level=26, bandage=True, nova=True, extra=False, aura=None, blink=False,
                 target_health=800):
        super().__init__(extra=extra)
        self.health, self.level, self.bandage, self.nova, self.aura = health, level, bandage, nova, aura
        self.blinked, self.logs, self.can_blink = False, [], blink
        self.driver.chat = self.chat
        self.target_health = target_health
        self.driver.linked_fight = None
        if blink:
            self.driver.cast_blink = self.blink

    def blink(self, state):
        self.commands.append('blink')
        self.blinked = True
        self.x -= 18

    def chat(self, command):
        self.commands.append(command)
        if command.startswith('/use [target=player]'):
            self.used = True

    used = False

    def state(self):
        s = super().state()
        if self.used:
            self.health = min(458, self.health+20)
        s.player.level, s.player.health, s.player.max_health = 24, self.health, 458
        s.combat_target = NS(entry_id=BEAR, dead=False, attackable=True, attacks_player=True, reaction=2,
                             health=self.target_health, max_health=1013, level=self.level)
        if self.aura and not self.used:
            s.target_auras = (self.aura,)
        if not self.nova:
            s.action_spells = tuple(replace(a, cooldown_ms=9000) for a in s.action_spells)
        if self.can_blink:
            s.action_spells += (NS(slot=9, spell_id=1953, name='Blink', usable=True, in_range=None,
                                   cooldown_ms=9000 if self.blinked else 0, key='9'),)
        s.actionbar_page, s.spell_targeting, s.recently_bandaged = 1, None, self.used
        s.mage_supplies = NS(bandage_bag=0, bandage_slot=14, bandage_item_id=3531 if self.bandage else 0,
                             bandage_quantity=9 if self.bandage else 0, potion_bag=1, potion_slot=9,
                             potion_item_id=858, potion_quantity=5)
        s.merchant_open = s.loot_open = s.trainer_open = False
        return s

    def survey(self, state, where, probe=False):
        _, mobs, unknown = super().survey(state, where, probe)
        for m in mobs:
            m.on_him, m.health, m.name, m.level = True, 900, '', self.level
        mobs[0].entry = BEAR
        mobs[0].position = Vec3(4 if self.rooted or self.aura else self.x+4, 0, 0)
        return state, mobs, unknown

    def fresh(self, s, *a):
        return self.state()

    def heal(self):
        self.commands.clear()
        consumables.emergency_heal(self.state(), driver=self.driver, fresh=self.fresh, log=self.logs.append,
                                   now=lambda: 100.)
        return any(c == '/use 1 9' for c in self.commands)

    def kite(self):
        self.commands.clear()
        ticks = iter(range(100, 10000))
        frost_kite(self.state(), driver=self.driver, fresh=self.fresh, log=self.logs.append,
                   sleep=lambda _: None, now=lambda: next(ticks))
        return self.commands


@pytest.fixture(autouse=True)
def mage(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.combat.class_runtime.combat_tactics', lambda s: mage_tactics)


def test_the_potion_waits_while_nova_and_a_bandage_can_do_it():
    bear = Bear(210)                       # 46%, Frost Nova ready: he drank here and cast the Nova a second later
    assert not bear.heal() and 'bandage first' in bear.logs[-1]
    commands = bear.kite()
    assert commands[0] == 'nova' and '/use [target=player] 0 14' in commands


@pytest.mark.parametrize('why', [
    dict(health=100),                      # below a quarter nothing waits
    dict(health=210, nova=False),
    dict(health=210, bandage=False),
    dict(health=210, extra=True),          # a second attacker hits through the bandage
])
def test_the_potion_still_goes_when_they_cannot(why):
    assert Bear(**why).heal()


def test_the_nova_is_kept_for_the_bandage_against_one_of_his_level_or_above():
    bear = Bear(357)                       # 78%: spent here on one free Fireball, gone at 35%
    assert bear.kite() == [] and 'Frost Nova kept' in bear.logs[-1]
    bear.health = 260
    assert bear.kite()[0] == 'nova'


def test_an_enemy_at_half_health_gets_the_nova_at_once():
    """The fight ends inside the root, and it cannot run for its friends."""
    bear = Bear(357, target_health=500)
    commands = bear.kite()
    assert commands[0] == 'nova' and 'down' in commands


@pytest.mark.parametrize('why', [dict(level=20), dict(bandage=False), dict(extra=True)])
def test_otherwise_the_early_nova_stays(why):
    assert Bear(357, **why).kite()[0] == 'nova'


def test_after_a_blink_from_a_frozen_bear_he_bandages():
    bear = Bear(210, aura='Frostbite', nova=False, blink=True)
    commands = bear.kite()
    assert commands[0] == 'blink' and '/use [target=player] 0 14' in commands
    healthy = Bear(400, aura='Frostbite', nova=False, blink=True)
    assert healthy.kite() == ['blink']
