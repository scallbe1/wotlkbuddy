from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.activity_priority_hud import (
    objective_estimate, show_activity_priority,
)
from wotlkbuddy.questing.interaction import KeyboardQuestInput


def test_objective_distance_excludes_giver_and_other_mob_camps():
    profile = NS(steps=(NS(objective_type='KillMob', entry=1501),),
                 quests=(NS(quest_id=364, objectives=(
                     NS(kind='KillMob', entry=1501, hotspots=(Vec3(42, 0, 0),)),
                     NS(kind='KillMob', entry=1502, hotspots=(Vec3(2, 0, 0),)),
                 )),))
    selected = NS(quest_id=364, profile_step=1)
    assert objective_estimate(profile, selected, NS(position=Vec3(0, 0, 0))) == 42


def test_priority_display_distinguishes_estimate_and_unknown():
    driver = NS(set_priority_status=Mock())
    show_activity_priority(driver, 'objective', 5.1)
    show_activity_priority(driver, 'delivery', float('inf'))
    assert [c.args for c in driver.set_priority_status.call_args_list] == [
        ('objective', 5), ('delivery', None)]


def test_priority_command_respects_focus_hud_flag_and_validates_input():
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    driver.chat = Mock()
    driver.wow_is_foreground = lambda: True
    driver.emergency_stop_requested = lambda: False
    driver.set_priority_status('objective', 42)
    driver.chat.assert_called_once_with('/wbtpriority objective 42')
    driver.native_hud_enabled = False
    driver.set_priority_status('delivery', 20)
    driver.chat.assert_called_once()
    with pytest.raises(ValueError):
        driver.set_priority_status('arbitrary')
    with pytest.raises(ValueError):
        driver.set_priority_status('pickup', -5)


def test_readiness_priority_is_allowlisted_and_deduplicated():
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    driver.chat = Mock()
    driver.wow_is_foreground = lambda: True
    driver.emergency_stop_requested = lambda: False
    driver.set_priority_status('resources')
    driver.set_priority_status('resources')
    driver.set_priority_status('preparation')
    assert [c.args[0] for c in driver.chat.call_args_list] == [
        '/wbtpriority resources unknown', '/wbtpriority preparation unknown']


def test_resource_recovery_restores_previous_quest_priority():
    from wotlkbuddy.questing.activity_priority_hud import begin_resource_priority, restore_priority
    driver = NS(_hud_priority=('objective',42),set_priority_status=Mock())
    state = NS(player=NS(health=20,max_health=100),resources=NS(mana=70,max_mana=100),
               mage_supplies=NS())
    previous = begin_resource_priority(driver,state,.70,.45,False,4,Mock())
    restore_priority(driver,previous)
    assert [c.args for c in driver.set_priority_status.call_args_list] == [
        ('resources',None),('objective',42)]
    driver.set_priority_status.reset_mock()
    state.player.health=100
    assert begin_resource_priority(driver,state,.70,.45,False,4,Mock()) is None
    driver.set_priority_status.assert_not_called()


# --- One priority model for the HUD, the console and the run log ---------------

import re
from pathlib import Path

from wotlkbuddy.questing import activity_priority_hud as aph

ADDON = Path(__file__).resolve().parents[1] / 'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua'


def addon_section():
    text = ADDON.read_text(encoding='utf-8')
    return text[text.index('-- BEGIN HUD ACTIVITY PRIORITY'):text.index('-- END HUD ACTIVITY PRIORITY')]


def test_addon_labels_match_the_python_priority_table():
    section = addon_section()
    table = section[section.index('local priorityLabels = {'):section.index('}', section.index('local priorityLabels = {'))]
    labels = dict(re.findall(r"^\s+(\w+)='([^']+)',$", table, re.M))
    assert labels == {kind: aph.priority_label(kind) for kind in aph.ACTIVITIES}
    for kind in aph.CLIENT_ACTIVITIES:
        assert f"value = '{aph.priority_label(kind)}'" in section


def test_every_tier_is_named_and_activities_use_known_tiers():
    assert sorted(aph.TIERS) == [1, 2, 3, 4, 5]
    for tier, label in {**aph.ACTIVITIES, **aph.CLIENT_ACTIVITIES}.values():
        assert tier in aph.TIERS and label


def test_priority_changes_are_logged_once_with_detail_and_distance(monkeypatch):
    lines = []
    monkeypatch.setattr(aph, 'log_priority', lines.append)
    driver = NS(set_priority_status=Mock())
    aph.show_activity_priority(driver, 'repair', 120.4, detail='Oliver Dwor')
    aph.show_activity_priority(driver, 'repair', 80, detail='Oliver Dwor')
    aph.show_activity_priority(driver, 'potions', None, detail='health')
    assert lines == ['Priority 4 Get ready: Repair equipment (Oliver Dwor) | start ~120 yd',
                     'Priority 4 Get ready: Buy potions (health)']


def test_activity_priority_returns_to_previous_status(monkeypatch):
    monkeypatch.setattr(aph, 'log_priority', lambda _: None)
    driver = NS(_hud_priority=('objective', 42), set_priority_status=Mock())
    with aph.activity_priority(driver, 'bandages'):
        pass
    assert [c.args for c in driver.set_priority_status.call_args_list] == [
        ('bandages', None), ('objective', 42)]


def test_restores_priority_only_when_the_function_changed_it(monkeypatch):
    monkeypatch.setattr(aph, 'log_priority', lambda _: None)
    driver = NS(_hud_priority=('objective', 42))
    def publish(kind, yards):
        driver._hud_priority = None if kind == 'clear' else (kind, yards)
    driver.set_priority_status = Mock(side_effect=publish)

    @aph.restores_priority
    def equip(*, driver, change):
        if change:
            aph.show_activity_priority(driver, 'gear', detail='Robe')
        return change

    assert equip(driver=driver, change=False) is False
    driver.set_priority_status.assert_not_called()
    assert equip(driver=driver, change=True) is True
    assert [c.args for c in driver.set_priority_status.call_args_list] == [
        ('gear', None), ('objective', 42)]


def test_driver_accepts_every_readiness_kind():
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    driver.chat = Mock()
    driver.wow_is_foreground = lambda: True
    driver.emergency_stop_requested = lambda: False
    for kind in aph.ACTIVITIES:
        driver.set_priority_status(kind)
    assert len(driver.chat.call_args_list) == len(aph.ACTIVITIES)
