from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.activity_priority_hud import (
    objective_estimate, show_activity_priority,
)
from wotlkbuddy.horde.interaction import KeyboardQuestInput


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
