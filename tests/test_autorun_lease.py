from unittest.mock import Mock
import pytest
from wotlkbuddy.live.autorun_lease import AutorunLease
from wotlkbuddy.live.control import LiveControlError

def lease(state):
    def turn_on():
        state[0]=True
    def stop():
        state[0]=False
    return AutorunLease(read_state=lambda:state[0],toggle_on=Mock(side_effect=turn_on),
                        stop_owned=Mock(side_effect=stop),guard=Mock())

@pytest.mark.parametrize('initial',[None,True])
def test_unknown_or_existing_autorun_is_not_toggled(initial):
    controller=lease([initial])
    with pytest.raises(LiveControlError):
        controller.start()
    controller.toggle_on.assert_not_called()
    controller.stop_owned.assert_not_called()

def test_cleanup_on_interruption():
    state=[False]
    controller=lease(state)
    with pytest.raises(KeyboardInterrupt):
        with controller.running():
            assert state[0] and controller.owned
            raise KeyboardInterrupt()
    assert not state[0] and not controller.owned
    controller.stop_owned.assert_called_once()

def test_failed_stop_remains_owned_and_blocks_restart():
    controller=lease([False])
    controller.start()
    controller.stop_owned=Mock()
    with pytest.raises(LiveControlError,match='stop not verified'):
        controller.stop()
    assert controller.owned
    with pytest.raises(LiveControlError):
        controller.start()

def test_missing_start_acknowledgement_attempts_cleanup():
    state=[False]
    controller=lease(state)
    controller.toggle_on=Mock()
    with pytest.raises(LiveControlError,match='start not verified'):
        controller.start()
    controller.stop_owned.assert_called_once()
    assert not controller.owned
