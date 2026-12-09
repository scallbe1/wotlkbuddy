from argparse import Namespace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing.quest_batching import active_delivery_deferrals, deliver_with_deferral
from wotlkbuddy.questing.session_objectives import wait_for_deferred_objective
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.live.control import LiveControlError


def state(complete=False):
    return NS(truncated=False,player=NS(guid='owner',level=12,dead=False),
              quests=(NS(quest_id=42,complete=complete,objectives=()),))


def test_live_session_waits_on_deferred_objective_instead_of_immediate_retry():
    from time import monotonic
    args=Namespace(_session_identity={'guid':'owner'},
                   _quest_deferrals={('owner',42):(monotonic()+120,12,0.)})
    report={}
    assert wait_for_deferred_objective(args,state(),NS(quest_id=42),report,Mock())
    assert report['active_objective']['status']=='temporarily_deferred'


def test_blocked_reward_preserved_and_excluded_until_expiry():
    args=Namespace(_delivery_deferrals={})
    error=EncounterRouteUnavailable('receiver blocked')
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    deliver=Mock(side_effect=error)
    current=state(True)
    with pytest.raises(EncounterRouteUnavailable):
        deliver_with_deferral(args,deliver,quest_id=42,capture=lambda:current,
                              driver=driver,log=Mock())
    assert active_delivery_deferrals(args,current)==(42,)
    expires=args._delivery_deferrals[('owner',42)]
    assert active_delivery_deferrals(args,current,now=lambda:expires+1)==()
    assert not args._delivery_deferrals


def test_control_error_does_not_defer_delivery():
    args=Namespace(_delivery_deferrals={})
    with pytest.raises(LiveControlError):
        deliver_with_deferral(args,Mock(side_effect=LiveControlError('focus lost')),
                              quest_id=42,capture=lambda:state(True),driver=Mock(),log=Mock())
    assert not args._delivery_deferrals
