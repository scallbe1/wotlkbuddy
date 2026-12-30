"""Independent tests of continuous-session orchestration."""
from argparse import Namespace
from unittest.mock import Mock
from types import SimpleNamespace as NS
from time import monotonic

import pytest

from session_cycles import stop_after
from wotlkbuddy.questing.session_controller import QuestSession
from wotlkbuddy.live.control import LiveControlError


def session(progress=None, recover=None):
    return QuestSession(Namespace(auto_minutes=180,monitor=0), progress or Mock(), recover or Mock(), monotonic())


def test_phase_passes_training_state_without_mutating_parent_args():
    s = session()
    s.train_level = 6
    s.phase('objectives')
    child = s.progress.call_args.args[0]
    assert child.only == 'objectives'
    assert child._continuous_training_check is True
    assert child._last_training_level == 6
    assert not hasattr(s.args, 'only')
    assert s.progress.call_args.kwargs == {
        '_skip_countdown': True, '_emit_report': False}


@pytest.mark.parametrize('mode', ['objectives', 'quests'])
def test_both_phases_share_recovery_and_do_not_advance_on_error(mode,monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.capture_monitor',lambda _:NS(truncated=False,player=NS(guid='player')))
    error = LiveControlError('verified encounter interruption')
    s = session(Mock(side_effect=error), Mock(return_value={'status': 'combat_cleared'}))
    assert s.guarded_phase(mode, 3) is None
    s.recover.assert_called_once_with(s.args, original_error=error)
    assert s.aggro_recoveries == 1
    assert s.recoveries == 0
    assert s.steps == [{'cycle': 3, 'action': 'aggro_recovery',
                        'recovery': {'status': 'combat_cleared'}}]


def test_prior_recoveries_do_not_exhaust_session_budget(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.capture_monitor',
                        lambda _:NS(truncated=False,player=NS(guid='player')))
    s = session(recover=Mock(return_value={'status':'combat_cleared'}))
    s.recoveries = 3
    s.aggro_recoveries = 5
    s.recover_phase(LiveControlError('failed'), 1)
    s.recover.assert_called_once()
    assert s.aggro_recoveries == 6


def test_training_level_is_shared_with_next_phase():
    s = session(Mock(return_value={'trained_spells': ['Fireball']}))
    assert not s.handle_objectives({
        'quest_turnin': {'status': 'turned_in', 'quest_id': 364},
        'levels_gained_this_run': 1, 'character_level_after': 6}, 1)
    assert s.train_level == 6
    assert s.steps[-1] == {'cycle': 1, 'action': 'train', 'trained_spells': ['Fireball']}


def test_repeat_death_recovers_again_without_releasing_activity(monkeypatch):
    from wotlkbuddy.questing.session_activity import Activity
    dead=NS(truncated=False,player=NS(guid='player',dead=True))
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.capture_monitor',lambda _:dead)
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.WindowsKeyboard',
        lambda:NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True))
    error=LiveControlError('Post-resurrection recovery interrupted: character died again')
    s=session(recover=Mock(side_effect=[error,{'status':'resurrected'}]))
    s.recover_phase(LiveControlError('initial death'),1)
    assert s.recover.call_count==2
    assert s.recover.call_args.kwargs['original_error'] is error
    assert s.recoveries==2
    assert [step['action'] for step in s.steps]==['redeath','death_recovery']
    assert s.activity.current is not Activity.RECOVERY


def test_no_safe_reclaim_remains_ghost_without_consuming_death_budget(monkeypatch):
    ghost=NS(truncated=False,player=NS(guid='player',dead=True),
             death_state=NS(ghost=True))
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.capture_monitor',lambda _:ghost)
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.WindowsKeyboard',
        lambda:NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True))
    s=session(recover=Mock(side_effect=LiveControlError('Reached corpse vicinity but no safe reclaim site found; remaining a ghost nearby')))
    s.recover_phase(LiveControlError('initial death'),1)
    assert s.recoveries==0
    assert s.steps[-1]['action']=='ghost_wait'


@pytest.mark.parametrize('mode',['objectives','quests'])
def test_interaction_combat_cleared_refreshes_next_cycle_without_route_wait(mode):
    from wotlkbuddy.questing.aggro_recovery import NpcInteractionInterrupted
    s=session(progress=Mock(side_effect=NpcInteractionInterrupted('journal refresh')))
    assert s.guarded_phase(mode,1) is None
    s.recover.assert_not_called()
    assert s.steps==[{'cycle':1,'action':'interaction_combat_cleared','reason':'journal refresh'}]


def test_recoverable_route_failure_waits_instead_of_death_recovery(monkeypatch):
    ok = NS(truncated=False,
            player=NS(guid='player', dead=False, in_combat=False))
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.capture_monitor',
        lambda _: ok)
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.WindowsKeyboard',
        lambda: NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True))
    monkeypatch.setattr('wotlkbuddy.questing.session_controller.time.sleep', lambda _s: None)
    error = LiveControlError('Navmesh route does not reach the quest destination (partial path)')
    s = session(progress=Mock(side_effect=error))
    assert s.guarded_phase('objectives', 1) is None
    s.recover.assert_not_called()
    assert s.recoveries == 0
    assert s.steps == [{'cycle': 1, 'action': 'retry_blocked_route',
                        'reason': str(error)}]


def test_unrecoverable_live_error_still_uses_death_recovery(monkeypatch):
    s = session(progress=Mock(side_effect=LiveControlError('player died')))
    calls = []
    monkeypatch.setattr(s, 'recover_phase',
                        lambda exc, cycle: calls.append((exc, cycle)))
    s.guarded_phase('objectives', 1)
    assert len(calls) == 1
    assert str(calls[0][0]) == 'player died'
    assert calls[0][1] == 1


def test_local_delivery_pickup_refreshes_before_empty_offer_stop():
    s = session(Mock(side_effect=[
        {'local_accepted_quests': {'Mordo': [363]},
         'active_objective': {'status': 'no_supported_objective'}},
        {'quest_turnin': {'status': 'turned_in', 'quest_id': 363}},
    ]))
    stop_after(s, 2)
    result = s.run()
    assert result['quest_ids_accepted'] == [363]
    assert result['quest_ids_turned_in'] == [363]
    assert [c.args[0].only for c in s.progress.call_args_list] == ['objectives', 'objectives']


def test_duplicate_local_pickup_does_not_force_endless_refresh():
    s = session()
    report = {'local_accepted_quests': {'Mordo': [363]},
              'active_objective': {'status': 'no_supported_objective'}}
    assert s.handle_objectives(report, 1) is False
    assert s.handle_objectives(report, 2) is True


def test_empty_offer_sweep_after_blocked_hunt_does_not_poison_next_turnin(monkeypatch):
    s=session()
    stop_after(s, 4)
    phase=Mock(side_effect=[
        None, {'accepted_quests': {}},
        None, {'accepted_quests': {}},
        {'quest_turnin': {'status':'turned_in','quest_id':3901}},
        {'quest_turnin': {'status':'turned_in','quest_id':3902}},
    ])
    monkeypatch.setattr(s,'guarded_phase',phase)
    result=s.run()
    assert result['status']=='cycle_limit'
    assert result['quest_ids_turned_in']==[3901,3902]
    assert [c.args for c in phase.call_args_list]==[
        ('objectives',1),('quests',1),('objectives',2),('quests',2),
        ('objectives',3),('objectives',4)]


def test_blocked_bag_recovery_after_interrupted_objective_stays_terminal(monkeypatch):
    s=session()
    stop_after(s, 4)
    phase=Mock(side_effect=[None,{'bag_space_recovery':{'status':'blocked','reason':'no safe merchant'}}])
    monkeypatch.setattr(s,'guarded_phase',phase)
    assert s.run()['status']=='bag_space_blocked'
    assert phase.call_count==2


def test_safe_hunt_timeout_resumes_objectives_without_offer_sweep(monkeypatch):
    from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
    import wotlkbuddy.questing.session_controller as controller

    state = NS(truncated=False, player=NS(guid='player', dead=False, in_combat=False))
    monkeypatch.setattr(controller, 'capture_monitor', lambda _: state)
    monkeypatch.setattr(controller, 'WindowsKeyboard', lambda: NS(
        emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True))
    error = HuntSliceExpired('player', 427, 'Quest combat time budget exhausted')
    s = session(progress=Mock(side_effect=[
        error, {'quest_turnin': {'status':'turned_in','quest_id':427}}]))
    stop_after(s, 2)
    result = s.run()
    assert result['quest_ids_turned_in'] == [427]
    assert [call.args[0].only for call in s.progress.call_args_list] == [
        'objectives', 'objectives']
    assert s.steps[0]['action'] == 'hunt_slice_yield'
    s.recover.assert_not_called()


@pytest.mark.parametrize('guid,focus', [('different', True), ('player', False)])
def test_hunt_timeout_does_not_resume_unsafe_state(monkeypatch, guid, focus):
    from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
    import wotlkbuddy.questing.session_controller as controller
    monkeypatch.setattr(controller, 'capture_monitor', lambda _: NS(
        truncated=False, player=NS(guid=guid, dead=False, in_combat=False)))
    monkeypatch.setattr(controller, 'WindowsKeyboard', lambda: NS(
        emergency_stop_requested=lambda: False, wow_is_foreground=lambda: focus))
    s = session(progress=Mock(side_effect=HuntSliceExpired(
        'player', 427, 'Quest combat time budget exhausted')))
    with pytest.raises(LiveControlError, match='Unsafe live state'):
        s.guarded_phase('objectives', 1)
    s.recover.assert_not_called()


@pytest.mark.parametrize('dead,combat,expected',[(True,False,'death_recovery'),
                                                  (False,True,'aggro_recovery')])
def test_supervisor_routes_arbitrary_phase_interruption_by_live_state(monkeypatch,dead,combat,expected):
    import wotlkbuddy.questing.session_controller as controller
    first=NS(truncated=False,player=NS(guid='player',dead=False,in_combat=False))
    after=NS(truncated=False,player=NS(guid='player',dead=dead,in_combat=combat))
    monkeypatch.setattr(controller,'capture_monitor',Mock(side_effect=[first,after,after]))
    monkeypatch.setattr(controller,'WindowsKeyboard',lambda:NS(
        emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True))
    s=session(progress=Mock(side_effect=LiveControlError('new unclassified action error')),
              recover=Mock(return_value={'status':'resurrected' if dead else 'combat_cleared'}))
    s.identity['guid']='player'
    assert s.guarded_phase('objectives',1) is None
    assert s.steps[-1]['action']==expected
    from wotlkbuddy.questing.session_supervisor import SupervisedInterruption
    assert isinstance(s.recover.call_args.kwargs['original_error'],SupervisedInterruption)


def test_supervisor_waits_for_focus_and_fresh_telemetry_without_input():
    from wotlkbuddy.questing.session_supervisor import observe_owner
    from wotlkbuddy.live.capture import TransientFrameUnavailable
    keyboard=NS(emergency_stop_requested=lambda:False,
                wow_is_foreground=Mock(side_effect=[False,True,True]))
    state=NS(truncated=False,player=NS(guid='player'))
    capture=Mock(side_effect=[TransientFrameUnavailable('frame missing'),state])
    sleeps=[]
    assert observe_owner(identity={'guid':'player'},capture=capture,keyboard=keyboard,
                         expired=lambda:False,sleep=sleeps.append) is state
    assert sleeps==[1.,1.] and capture.call_count==2


def test_supervisor_never_switches_character():
    from wotlkbuddy.questing.session_supervisor import observe_owner,SessionIdentityChanged
    keyboard=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    with pytest.raises(SessionIdentityChanged):
        observe_owner(identity={'guid':'player'},capture=lambda:NS(truncated=False,
            player=NS(guid='other')),keyboard=keyboard,expired=lambda:False,sleep=lambda _:None)


def test_supervisor_logs_actual_nested_recovery_exception(monkeypatch):
    from wotlkbuddy.questing.session_supervisor import supervise_interruption
    import wotlkbuddy.live.console_log as console
    log=Mock()
    monkeypatch.setattr(console,'log_console',log)
    state=NS(truncated=False,player=NS(guid='player',dead=True,in_combat=False))
    owner=NS(identity={'guid':'player'},steps=[],
             recover_phase=Mock(side_effect=LiveControlError('actual nav failure')))
    keyboard=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    supervise_interruption(owner,LiveControlError('corpse'),1,capture=lambda:state,
                            keyboard=keyboard,sleep=lambda _:None)
    assert owner.steps[-1]['reason']=='actual nav failure'
    log.assert_called_once_with('Recovery failed (LiveControlError): actual nav failure')


def test_local_objective_retry_does_not_launch_offer_phase(monkeypatch):
    s=session()
    stop_after(s, 2)
    phase=Mock(side_effect=[
        {'active_objective':{'status':'local_retry','quest_id':408}},
        {'quest_turnin':{'status':'turned_in','quest_id':408}}])
    monkeypatch.setattr(s,'guarded_phase',phase)
    assert s.run()['quest_ids_turned_in']==[408]
    assert [c.args for c in phase.call_args_list]==[('objectives',1),('objectives',2)]


def test_supervised_ordinary_hunt_failure_immediately_refreshes_objectives(monkeypatch):
    import wotlkbuddy.questing.session_controller as controller
    from wotlkbuddy.questing.quest_priority import remember_quest_deferral
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    state=NS(truncated=False,player=NS(guid='player',level=15,dead=False,in_combat=False),
        quests=(NS(quest_id=408,complete=False,objectives=()),))
    monkeypatch.setattr(controller,'capture_monitor',lambda _:state)
    monkeypatch.setattr(controller,'WindowsKeyboard',lambda:NS(
        emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True))
    monkeypatch.setattr(controller.time,'sleep',lambda _:None)
    def blocked(args,**kwargs):
        err=EncounterRouteUnavailable('temporary obstruction')
        remember_quest_deferral(state,408,args._quest_deferrals,err)
        raise err
    s=session(progress=blocked)
    s.identity['guid']='player'
    report=s.guarded_phase('objectives',1)
    assert report['active_objective']['status']=='local_retry'
    assert not s.handle_objectives(report,1)


def test_the_same_geometric_refusal_stops_re_queueing_the_same_walk():
    """Live Arlan 20261216-234838: 'Route requires unverified vertical transport
    at leg 64' was retried 154 times across 80 cycles in the Undercity while
    other work sat unranked. Geometry does not change between cycles."""
    s = session()
    reason = ('Route requires unverified vertical transport at leg 64: '
              '(1532.10,240.73,-41.24) -> (1555.30,241.02,-4.10)')
    report = {'active_objective': {'status': 'local_retry', 'quest_id': 462,
                                   'reason': reason}}
    assert s.handle_objectives(report, 1) is False
    assert s.handle_objectives(report, 2) is False
    assert s.handle_objectives(report, 3) is True
    assert s.reason == 'local_route_geometry_blocked'
    assert any(step['action'] == 'local_retry_giving_up' for step in s.steps)


def test_a_different_refusal_reason_starts_the_count_again():
    s = session()
    for cycle, reason in enumerate(('first obstruction', 'second obstruction',
                                    'first obstruction'), start=1):
        report = {'active_objective': {'status': 'local_retry',
                                       'reason': reason}}
        assert s.handle_objectives(report, cycle) is False, reason


@pytest.mark.parametrize('dead', [False, True])
def test_a_run_begins_with_who_he_is_and_with_getting_up(monkeypatch, dead):
    """The operator 20261230: 'ugly and meaningless dialog'. It went to town first, and then found him dead."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import session_controller as sc
    said, done = [], []
    state = NS(player=NS(name='Arlan', level=30, dead=dead, in_combat=False, guid='me', class_token='MAGE'), truncated=False,
               player_xp=44921, player_xp_max=47400)
    monkeypatch.setattr(sc, 'WindowsKeyboard', lambda: None)
    monkeypatch.setattr(sc, 'log_console', said.append)
    session = sc.QuestSession.__new__(sc.QuestSession)
    session.wait_for_character = lambda _: state
    session.interrupted = lambda exc, cycle: done.append(str(exc))
    session.begin()
    assert said == ['Arlan, level 30, 44,921 of 47,400 XP'] and done == (['corpse'] if dead else [])


@pytest.mark.parametrize('dead', [False, True])
def test_a_run_starts_with_nothing_known_about_him(monkeypatch, tmp_path, dead):
    """Live 20261230-164942: 'No verified session character'. Only the screen and the keyboard are stand-ins here."""
    import time
    from argparse import Namespace
    from wotlkbuddy.live import capture, self_update
    from wotlkbuddy.questing import session_controller as sc
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(self_update, 'ready_wow', lambda *_, **__: None)
    monkeypatch.setattr(time, 'sleep', lambda _: None)
    hero = dict(name='Arlan', level=30, in_combat=False, guid='me', class_token='MAGE')
    frames = iter([None, NS(truncated=True, player=NS(guid=''))])
    him = NS(player=NS(dead=dead, **hero), truncated=False, player_xp=44921, player_xp_max=47400)

    def look(_=0):
        state = next(frames, him)
        if state is None:
            raise capture.TransientFrameUnavailable('still loading')
        return state
    said, order = [], []
    monkeypatch.setattr(sc, 'capture_monitor', look)
    monkeypatch.setattr(sc, 'log_console', said.append)
    monkeypatch.setattr(sc, 'WindowsKeyboard',
                        lambda: NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True))

    def stage(args, **_):
        order.append(args.only)
        raise sc.SessionFocusLost('WoW lost foreground; the test ends here')

    def recover(*_, **__):
        order.append('up')
        him.player.dead = False
        return {}
    args = Namespace(only='continuous', enable_input=True, countdown=2., max_cycles=12, auto_minutes=20, monitor=0)
    with pytest.raises(sc.SessionFocusLost):
        sc.run_continuous(args, progress=stage, recover=recover)
    assert 'Arlan, level 30, 44,921 of 47,400 XP' in said
    assert order == ['up']*dead+['objectives']
