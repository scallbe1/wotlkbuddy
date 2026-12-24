"""Live 20261224-165926: Citizen Wilkes had 138 health left when he was given up and turned away from."""
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from test_aggro_look_around import driver, snapshot
from test_defensive_readiness import GUID, armed

from wotlkbuddy.live.control import CombatInterrupted, LiveControlError
from wotlkbuddy.questing.aggro_recovery import settle_aggro
from wotlkbuddy.questing.defense import settle_previous_cast

LUA = Path(__file__).resolve().parents[1]/'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua'
MISSED = 'Two casts without confirmed damage to verified attacker (last Frostbolt)'


def bitten(health, attacking=True):
    state = snapshot(health=health)
    state.player.target_guid = GUID
    state.combat_target = NS(entry_id=1525, attackable=True, dead=False, health=138,
                             attacks_player=attacking, fireball_in_range=True)
    return state


def test_two_misses_do_not_end_a_fight_with_the_one_hitting_him():
    logs = []
    assert settle_previous_cast(armed(1), (GUID, 1525, 29, 'Frostbolt'), 1, log=logs.append) == 0
    assert 'fighting on' in logs[-1]
    away = armed(1)
    away.combat_target.attacks_player = False           # evading, or after someone else
    with pytest.raises(CombatInterrupted):
        settle_previous_cast(away, (GUID, 1525, 29, 'Frostbolt'), 1, log=logs.append)


@pytest.mark.parametrize('attacking,turns', [(True, 0), (False, 1)])
def test_he_does_not_turn_away_from_the_enemy_he_has_targeted(attacking, turns):
    look = Mock(return_value=bitten(100, attacking))
    slept = []
    defend = Mock(side_effect=[LiveControlError(MISSED), snapshot(health=90, combat=False)])
    settle_aggro(initial=bitten(132), capture=lambda: bitten(100, attacking), driver=driver(), defend=defend,
                 sleep=slept.append, now=lambda: 0., log=lambda _: None, look=look)
    assert look.call_count == turns
    assert sum(slept) == (.5 if attacking else 2.)      # and is back in the fight at once


def test_cast_bar_error_and_auras_go_before_anything_that_can_fill_the_frame():
    source = LUA.read_text()
    after = source.index('demo.header(appendLine)\n    -- His cast bar')
    kills, quests = source.index("'KD',tostring(k.seq)"), source.index("appendLine(table.concat({'Q'")
    for row in ("{'CT', safe(castName,44)", "{'UE',tostring(lastUiError.seq)", "{'player','AP',UnitBuff}"):
        assert source.count(row) == 1
        assert after < source.index(row) < kills < quests


def test_the_sale_list_stays_out_of_a_fight():
    assert 'combat ~= 1 and GetContainerItemQuestInfo and' in LUA.read_text()


@pytest.mark.skipif(shutil.which('luac5.1') is None and shutil.which('luac') is None, reason='no Lua compiler')
def test_the_addon_compiles():
    compiler = shutil.which('luac5.1') or shutil.which('luac')
    assert subprocess.run([compiler, '-p', str(LUA)], capture_output=True).returncode == 0
