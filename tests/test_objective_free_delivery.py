"""Regression for an accepted starter delivery whose journal flag is false."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.horde.delivery_readiness import can_visit_receiver
from wotlkbuddy.horde.merchant import next_ready_profile_turnin
from wotlkbuddy.horde.profile import load_horde_profile
from wotlkbuddy.horde.return_turnin import return_and_turnin
from wotlkbuddy.live.codec import QuestRecord, QuestObjective
from test_horde_return_turnin_v020 import snapshot, FakeDriver, FakeNav, FakeDb, START


def native_profile():
    return load_horde_profile(Path(__file__).resolve().parents[1] /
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
