"""Equip decisions are narrated: worn slot stats, found stats, then verdict."""
from dataclasses import replace

import pytest

from wotlkbuddy.horde.gear import _stats_human, equip_mage_upgrades
from wotlkbuddy.live.codec import (
    ClientTelemetry, EquippedArmor, PlayerRecord, PlayerResources, QuestDialog,
    TelemetryError, parse_payload,
)


def snap(**changes):
    p = PlayerRecord('Aarr', '0x000000000000025F', 2, 70, 70,
        False, False, .5, .6, 2, 12, 'Deathknell', '', '')
    r = PlayerResources(150, 150, 10, 16, 100, 0, 150, 'MAGE', 'Scourge')
    s = ClientTelemetry(1, p, (), resources=r, dialog=QuestDialog('none', 0))
    return replace(s, **changes)


class Clock:
    def __init__(self):
        self.value = 0.
    def now(self):
        return self.value
    def sleep(self, amount):
        self.value += amount


class Driver:
    def __init__(self):
        self.commands = []
        self.on_chat = None
    def wow_is_foreground(self):
        return True
    def emergency_stop_requested(self):
        return False
    def chat(self, command):
        self.commands.append(command)
        if self.on_chat:
            self.on_chat(command)


BASE = (b'P\tAarr\t0x000000000000025F\t2\t70\t70\t0\t0\t0.5\t0.6\t2\t12\tDeathknell\t\t\n'
        b'S\t150\t150\t10\t16\t100\t0\t150\tMAGE\tScourge\n')


def test_legacy_short_rows_still_parse():
    parsed = parse_payload(BASE + b'W\t15\t11847\t2\t0\nZ\t1\nWG\t1\n', 3)
    worn = parsed.equipped_armor[0]
    assert worn.name == '' and worn.stats == ''


def test_extended_rows_carry_name_and_stats():
    parsed = parse_payload(BASE +
        b'W\t10\t3275\t5\t50\tFlax Gloves\tINT12,STA6\n'
        b'U\t0\t1\t3277\t16\t9\t1\t88\t1\tExecutor Staff\tSPD14\n'
        b'Z\t1\nWG\t1\n', 3)
    worn = parsed.equipped_armor[0]
    assert (worn.name, worn.stats) == ('Flax Gloves', 'INT12,STA6')
    found = parsed.bag_armor[0]
    assert (found.name, found.stats) == ('Executor Staff', 'SPD14')


def test_malformed_stat_token_rejects_the_row():
    with pytest.raises(TelemetryError):
        parse_payload(BASE + b'W\t10\t3275\t5\t50\tFlax Gloves\tZZZ12\nZ\t1\nWG\t1\n', 3)


def test_stats_humanizer():
    assert _stats_human('SPD12,STA-3') == '+12 Spell Power, -3 Stamina'
    assert _stats_human('') == 'no caster stats'


def test_equip_log_narrates_worn_then_found_then_verdict():
    from wotlkbuddy.live.codec import BagArmor
    clock, d, log = Clock(), Driver(), []
    state = {'equipped': False, 'seq': 0}

    def capture():
        state['seq'] += 1
        return snap(
            sequence=state['seq'], gear_scan_complete=True,
            bag_armor=() if state['equipped'] else (
                BagArmor(0, 1, 3275, 10, 5, 1, 50, True, 'Flax Gloves', 'INT12,STA6'),),
            equipped_armor=((EquippedArmor(10, 3275, 5, 50, 'Flax Gloves', 'INT12,STA6')
                             if state['equipped'] else
                             EquippedArmor(10, 9999, 4, 20, 'Battered Gloves', 'STA2')),))

    d.on_chat = lambda c: state.__setitem__('equipped', True)
    equipped = equip_mage_upgrades(capture=capture, driver=d, log=log.append,
                                   now=clock.now, sleep=clock.sleep)
    assert equipped == (3275,)
    text = '\n'.join(log)
    assert 'Inspecting Mage cloth hands: worn Battered Gloves ' \
        '(item level 4; +2 Stamina; mage score 20)' in text
    assert 'Found cloth Flax Gloves (item level 5; +12 Intellect, ' \
        '+6 Stamina; mage score 50): better than worn (mage score 20), equipping' in text
    assert 'Equipment confirmed' in text
