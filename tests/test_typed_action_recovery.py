from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.live.control import (
    LiveControlError, MovementInterrupted, CombatInterrupted,
    TargetInterrupted, SupplyInterrupted, InteractionInterrupted)
from wotlkbuddy.horde.hunt_routes import recoverable_hunt_failure
from wotlkbuddy.horde.aggro_recovery import recoverable_aggro_error
from wotlkbuddy.horde.quest_priority import defer_blocked_quest, active_deferrals


@pytest.mark.parametrize('error',[MovementInterrupted,TargetInterrupted])
def test_route_recovery_does_not_depend_on_message(error):
    assert recoverable_hunt_failure(error('new diagnostic wording'))


@pytest.mark.parametrize('error',[CombatInterrupted,TargetInterrupted,SupplyInterrupted])
def test_combat_recovery_does_not_depend_on_message(error):
    assert recoverable_aggro_error(error('new diagnostic wording'))


@pytest.mark.parametrize('error',[MovementInterrupted,TargetInterrupted,CombatInterrupted,
                                  SupplyInterrupted,InteractionInterrupted])
def test_task_failure_defers_objective_without_permanent_blacklist(error):
    state=NS(player=NS(guid='p',level=11),quests=(
        NS(quest_id=42,complete=False,objectives=()),),action_spells=())
    memory={}
    with pytest.raises(error):
        with defer_blocked_quest(state,42,memory,now=lambda:100.):
            raise error('new diagnostic wording')
    assert active_deferrals(state,memory,now=lambda:101.)=={42:220.}
    state.player.level=12
    assert not active_deferrals(state,memory,now=lambda:102.)


def test_focus_and_identity_failures_are_not_ordinary_task_failures():
    for message in ('Escape pressed','Player identity changed'):
        error=LiveControlError(message)
        assert not recoverable_hunt_failure(error)
        assert not recoverable_aggro_error(error)
