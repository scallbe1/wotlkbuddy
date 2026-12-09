"""Session training policy and post-hand-in verification tests."""
from argparse import Namespace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.questing import session_training as training
from wotlkbuddy.live.control import LiveControlError


@pytest.mark.parametrize('automatic,level,expected', [
    (False, 6, False), (True, 3, False), (True, 4, True),
])
def test_initial_training_priority(monkeypatch, automatic, level, expected):
    snapshot = NS(player=NS(guid='guid', name='Aarr', level=level),
                  resources=NS(money_copper=100, free_bag_slots=5))
    monkeypatch.setattr(training, 'estimated_vendor_copper', Mock(return_value=0))
    monkeypatch.setattr(training, 'load_goal', Mock(return_value=None))
    _, goal, due = training.training_priority(
        Namespace(_continuous_training_check=automatic),
        cap=lambda: snapshot, quest_profile=object(), log=Mock())
    assert goal is None
    assert due is expected


def test_no_training_due_does_not_visit_trainer(monkeypatch):
    monkeypatch.setattr(training, 'training_priority', Mock(return_value=(None, None, False)))
    visit = Mock()
    monkeypatch.setattr(training, 'visit_and_train', visit)
    training.execute_training_phase(
        Namespace(only='objectives'), quest_profile=None, profiles_root=None,
        cap=Mock(), driver=Mock(), location=Mock(), pid=1, nav=Mock(), db=Mock(),
        hud=Mock(), set_native_status=Mock(), serialize_vendor_sale=Mock(),
        report={}, log=Mock())
    visit.assert_not_called()


@pytest.mark.parametrize('history,active,valid', [
    (True, False, True), (False, False, False), (True, True, False),
])
def test_trainer_quest_requires_server_completion_and_journal_removal(history, active, valid):
    trainer = NS(entry=123, name='Trainer')
    profile = NS(steps=[NS(kind='turnin', entry=123, npc_name='Trainer', quest_id=364)])
    state = NS(quest_completions=((364, history),),
               quests=(NS(quest_id=364),) if active else ())
    report = {}
    kwargs = dict(quest_profile=profile, trainer=trainer, handed_in=(364,),
                  cap=lambda: state, hud=Mock(), report=report)
    if valid:
        training.verify_trainer_quests(**kwargs)
    else:
        with pytest.raises(LiveControlError, match='contradicted'):
            training.verify_trainer_quests(**kwargs)
    assert report['post_training_quest_verification']['364'] == {
        'server_history_complete': history, 'still_in_journal': active}


def test_training_phases_always_reach_the_hearth_bind(monkeypatch):
    # First Aid learned and no ranks outstanding would otherwise let a
    # cycle finish with no innkeeper walk ever scheduled again.
    from wotlkbuddy.questing import first_aid as first_aid_module
    from wotlkbuddy.questing import hearth as hearth_module
    calls = []
    monkeypatch.setattr(training, 'execute_training_phase',
                        lambda *a, **kw: calls.append('class'))
    monkeypatch.setattr(first_aid_module, 'first_aid_phase',
                        lambda *a, **kw: calls.append('first_aid'))
    monkeypatch.setattr(hearth_module, 'ensure_hearth_bound',
                        lambda **kw: calls.append('bind'))
    training.run_training_phases(
        NS(), quest_profile=None, profiles_root=None,
        cap=lambda: None, driver=NS(), location=lambda: None, pid=1,
        nav=None, db=None, hud=Mock(), set_native_status=Mock(),
        serialize_vendor_sale=Mock(), report={}, log=lambda _m: None)
    assert calls == ['class', 'first_aid', 'bind']


def test_completed_same_level_training_skips_vendor_valuation(monkeypatch):
    snapshot=NS(player=NS(guid='guid',name='Tras',level=14),
                resources=NS(money_copper=13751,free_bag_slots=20))
    goal=NS(level=14,pending=())
    monkeypatch.setattr(training,'load_goal',Mock(return_value=goal))
    estimate=Mock(side_effect=AssertionError('no vendor valuation needed'))
    monkeypatch.setattr(training,'estimated_vendor_copper',estimate)
    for mode in ('objectives','quests'):
        assert training.training_priority(Namespace(only=mode,_continuous_training_check=mode=='objectives'),
            cap=lambda:snapshot,quest_profile=object(),log=Mock())==(snapshot,goal,False)
    estimate.assert_not_called()
