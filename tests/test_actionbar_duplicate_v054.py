"""Regression for observed physical action slots, duplicate prevention and key choice."""
from dataclasses import replace

import pytest

from test_class_combat_runtime_v049 import state
from wotlkbuddy.combat.runtime import (
    require_verified_combat_key)
from wotlkbuddy.questing.interaction import KeyboardQuestInput, _DIGITS
from wotlkbuddy.live.codec import (
    ActionSpell, ObservedBarSpell, TelemetryError, parse_payload)


PLAYER = (b'P\tAarr\t0x000000000000025F\t4\t87\t87\t0\t0\t'
          b'0.51\t0.52\t2\t12\tDeathknell\t\t\n')


def test_two_fireballs_are_reported_as_two_occupied_physical_slots():
    data = (PLAYER + b'AH\t1\n'
            b'AB\t2\t133\tFireball\t1\n'
            b'AB\t6\t133\tFireball\t0\n'
            b'AS\t2\t133\tFireball\t1\t1\t0\n'
            b'ES\t9\n')
    snap = parse_payload(data, 7)
    assert snap.actionbar_inspected
    assert snap.observed_bar_spells == (
        ObservedBarSpell(2,133,'Fireball',True),
        ObservedBarSpell(6,133,'Fireball',False))
    assert [a.slot for a in snap.action_spells] == [2]
    assert snap.empty_action_slot == 9
    require_verified_combat_key(replace(snap,resources=state().resources))


def test_actionbar_inventory_rejects_conflicting_or_malformed_rows():
    invalid = (
        b'AH\t1\nAH\t1\n',
        b'AH\t0\nAB\t2\t133\tFireball\t1\n',
        b'AH\t1\nAB\t2\t133\tFireball\t2\n',
        b'AH\t1\nAB\t2\t133\tFireball\t1\nAB\t2\t133\tFireball\t1\n',
        b'AH\t1\nAB\t2\t133\tFireball\t0\nAS\t2\t133\tFireball\t1\t1\t0\n',
        b'AH\t1\nAB\t2\t133\tFireball\t1\nAS\t2\t116\tFrostbolt\t1\t1\t0\n',
        b'AH\t1\nAB\t2\t133\tFireball\t1\nES\t2\n',
        b'AH\t1\nAS\t2\t133\tFireball\t1\t1\t0\n',
        b'AB\t2\t133\tFireball\t1\n',
    )
    for data in invalid:
        with pytest.raises(TelemetryError):
            parse_payload(PLAYER+data, 7)


def test_duplicate_identical_verified_actions_use_lowest_digit_key():
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    taps = []
    driver._tap = taps.append
    snap = state(actions=(
        ActionSpell(6,133,'Fireball',True,True,0),
        ActionSpell(2,133,'Fireball',True,True,0)))
    driver.cast_action_spell(snap,133)
    assert taps == [_DIGITS['2']]

