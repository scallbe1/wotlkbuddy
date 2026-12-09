from argparse import Namespace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing.session_controller import QuestSession
from wotlkbuddy.questing.session_supervisor import (
    finish_active_combat, SessionFocusLost, SupervisedInterruption)
from wotlkbuddy.live.control import CombatInterrupted


def frame(combat=False,dead=False):
    return NS(truncated=False,player=NS(guid='owner',in_combat=combat,dead=dead))


def keyboard(focus=True):
    return NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:focus)


@pytest.mark.parametrize('dead',[False,True])
def test_budget_end_finishes_live_combat_without_starting_new_work(dead):
    session=QuestSession(Namespace(max_cycles=80),Mock(),Mock(),0)
    session.identity['guid']='owner'
    session.recover_phase=Mock(side_effect=[CombatInterrupted('retry fight'),None])
    capture=Mock(side_effect=[frame(True),frame(True),frame(True),frame(True),frame(dead=dead)])
    finish_active_combat(session,capture=capture,keyboard=keyboard(),sleep=lambda _:None)
    assert session.recover_phase.call_count==2
    assert session.steps[-1]['action']=='recovery_retry'
    assert session.progress.call_count==0


def test_recovery_can_defend_after_time_budget(monkeypatch):
    session=QuestSession(Namespace(monitor=0,auto_minutes=5),Mock(),
        Mock(return_value={'status':'combat_cleared'}),0)
    session.identity['guid']='owner'
    monkeypatch.setattr(session,'time_expired',lambda:True)
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.capture_monitor',lambda _:frame(True))
    session.recover_phase(SupervisedInterruption('work budget ended'),1)
    session.recover.assert_called_once()
    assert session.steps[-1]['action']=='aggro_recovery'


def test_lost_focus_is_terminal_at_budget_boundary():
    session=QuestSession(Namespace(max_cycles=80),Mock(),Mock(),0)
    session.identity['guid']='owner'
    capture=Mock()
    with pytest.raises(SessionFocusLost):
        finish_active_combat(session,capture=capture,keyboard=keyboard(False),sleep=lambda _:None)
    capture.assert_not_called()
    session.recover.assert_not_called()
