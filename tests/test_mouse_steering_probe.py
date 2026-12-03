from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.mouse_steering import measure_mouse_yaw
from wotlkbuddy.live.control import LiveControlError

def sample(facing=0, x=0, combat=False):
    return (NS(truncated=False,player=NS(dead=False,in_combat=combat,guid='mage')),
            NS(position=Vec3(x,0,0),facing_rad=facing,map_id=0,player_guid='mage'))

def test_calibrates_signed_yaw_from_stationary_observation():
    drag=Mock()
    result=measure_mouse_yaw(12,sample=Mock(side_effect=[sample(),sample(.24)]),
                            drag=drag,guard=lambda:None)
    assert result.radians_per_pixel==pytest.approx(.02)
    assert drag.call_count==1

def test_no_response_or_translation_fails_closed():
    for end in (sample(),sample(.3,x=2),sample(.3,combat=True)):
        with pytest.raises(LiveControlError):
            measure_mouse_yaw(12,sample=Mock(side_effect=[sample(),end]),drag=Mock(),guard=lambda:None)

def test_combat_preflight_prevents_drag():
    drag=Mock()
    with pytest.raises(LiveControlError):
        measure_mouse_yaw(12,sample=lambda:sample(combat=True),drag=drag,guard=lambda:None)
    drag.assert_not_called()
