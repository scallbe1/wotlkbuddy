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
