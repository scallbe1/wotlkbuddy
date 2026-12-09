"""Regression for an accepted starter delivery whose journal flag is false."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.questing.delivery_readiness import can_visit_receiver
from wotlkbuddy.questing.merchant import next_ready_profile_turnin
from wotlkbuddy.questing.profile import load_questing_profile
from wotlkbuddy.questing.return_turnin import return_and_turnin
from wotlkbuddy.live.codec import QuestRecord, QuestObjective
from test_horde_return_turnin_v020 import snapshot, FakeDriver, FakeNav, FakeDb, START


def native_profile():
    return load_questing_profile(Path(__file__).resolve().parents[1] /
        'src/wotlkbuddy/profiles/Horde/Starter/Tirisfal-Glades-1-12.xml')


def test_delivery_without_complete_flag_reaches_guarded_handin():
    profile = native_profile()
    quest = QuestRecord(363, 1, False, 'Rude Awakening')
    state = replace(snapshot(), quests=(quest,))
    assert next_ready_profile_turnin(profile, state) == quest
    position = [START]
    called = []
    def world(s):
        v = position[0]
        return 77, NS(map_id=0, player_guid=s.player.guid, position=v,
                      x=v.x, y=v.y, z=v.z)
    def travel(points, **kwargs):
        position[0] = points[-1]
        return NS(stopped_reason='complete')
    def turnin(*args, **kwargs):
        called.append(kwargs['quest_id'])
        return NS(status='turned_in')
    result = return_and_turnin(profile=profile, quest_id=363, pid=77,
        capture=lambda: state, driver=FakeDriver(), nav=FakeNav(),
        spawns=FakeDb(), world_position=world, travel=travel, turnin=turnin)
    assert result.status == 'turned_in'
    assert called == [363]
    assert position[0] != START
    assert state.quests[0].complete is False


def test_empty_journal_objectives_do_not_authorize_combat_quest_delivery():
    profile = native_profile()
    assert not can_visit_receiver(profile, QuestRecord(364, 2, False, 'The Mindless Ones'))
    assert not can_visit_receiver(profile, QuestRecord(363, 1, False, 'Wrong title'))
    assert not can_visit_receiver(profile, QuestRecord(363, 1, False, 'Rude Awakening',
        (QuestObjective(1, False, 'event', 'Unfinished'),)))
    assert not can_visit_receiver(profile, QuestRecord(999999, 1, False, 'Unknown'))


def test_objective_free_delivery_deferral_survives_false_complete_flag():
    import pytest
    from wotlkbuddy.questing.quest_batching import deliver_with_deferral, active_delivery_deferrals, choose_ready_turnin
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    profile=native_profile()
    quest=QuestRecord(363,1,False,'Rude Awakening')
    state=replace(snapshot(),quests=(quest,))
    args=NS(only='objectives',_continuous_training_check=True,
            _delivery_deferrals={},_delivery_resume={})
    def blocked(**kwargs):
        raise EncounterRouteUnavailable('No safe route')
    with pytest.raises(EncounterRouteUnavailable):
        deliver_with_deferral(args,blocked,profile=profile,quest_id=363,
            capture=lambda:state,driver=FakeDriver(),log=lambda _:None)
    assert active_delivery_deferrals(args,state)==(363,)
    assert choose_ready_turnin(args,profile,state,NS(position=START),log=lambda _:None) is None


def test_delivery_death_triggers_longer_backoff():
    import pytest
    from wotlkbuddy.questing.quest_batching import deliver_with_deferral, active_delivery_deferrals
    from wotlkbuddy.live.control import LiveControlError
    from time import monotonic
    profile=native_profile()
    state=replace(snapshot(),quests=(QuestRecord(363,1,False,'Rude Awakening'),))
    dead=replace(state,player=replace(state.player,dead=True))
    frames=iter((state,dead))
    args=NS(_delivery_deferrals={},_delivery_resume={})
    def failed(**kwargs):
        raise LiveControlError('Character died during travel')
    with pytest.raises(LiveControlError):
        deliver_with_deferral(args,failed,profile=profile,quest_id=363,
            capture=lambda:next(frames),driver=FakeDriver(),log=lambda _:None)
    assert args._delivery_deferrals[(state.player.guid,363)]>monotonic()+590
    assert active_delivery_deferrals(args,state)==(363,)
