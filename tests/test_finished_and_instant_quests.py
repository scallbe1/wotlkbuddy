"""Live 20261227-163625: stops for quests long done, two windows misread, a bundle never opened."""
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from test_instant_quest_rewards import NAME, NPC, PROFILE, TITLE, QID, frame
from wotlkbuddy.live import quest_history
from wotlkbuddy.live.codec import QuestDialog
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import quest_containers, quest_offers
from wotlkbuddy.questing.group_quests import not_for_him
from wotlkbuddy.questing.instant_quests import COMPLETE_IF_READY, repeatable_quests


def seen(seq, *done):
    return replace(frame(seq, 'none'), quest_completions=tuple((q, True) for q in done))


def test_quests_from_earlier_frames_and_runs_stay_finished(monkeypatch):
    quest_history.with_history(seen(1, 5, 6))
    assert dict(quest_history.with_history(seen(2, 6383)).quest_completions) == {5: True, 6: True, 6383: True}
    monkeypatch.setattr(quest_history, '_known', {})            # the next run
    assert {q for q, _ in quest_history.with_history(seen(3)).quest_completions} == {5, 6, 6383}


def test_a_quest_he_has_again_is_not_called_finished():
    quest_history.with_history(seen(1, 5))
    again = replace(seen(2), quests=(NS(quest_id=5, title='x'),))
    assert quest_history.with_history(again) is again


def test_battlegrounds_and_pvp_are_never_for_him():
    for quest in (8370, 8426, 8404, 8568, 7142, 7843, 13234):
        assert not_for_him(quest, 80), quest
    assert not not_for_him(6621, 34)


def test_what_the_operator_does_not_want_is_not_taken():
    """The operator 20261228: 'should probably just block those quests from being taken then'"""
    from wotlkbuddy.questing.givers_on_the_way import known_givers
    import inspect
    for quest in (480, 6543, 6545, 6546, 6547, 6571, 6581, 1090, 1092):
        assert not_for_him(quest, 29), quest
    assert 'not_for_him(qid' in inspect.getsource(known_givers)


def progress(seq):
    return replace(frame(seq, 'none'), dialog=QuestDialog('progress', 0, TITLE))


def offers(frames, driver, clock=None):
    clock = clock or iter(range(500))
    return quest_offers.accept_npc_offers(npc_name=NAME, npc_id=NPC, capture=Mock(side_effect=frames), driver=driver,
        profile=PROFILE, allowed_quest_ids=frozenset((QID,)), sleep=lambda _: None, now=lambda: next(clock)/10,
        accept_existing_detail=True, log=Mock())


@pytest.fixture
def driver():
    d = Mock()
    d.emergency_stop_requested.return_value = False
    return d


@pytest.mark.parametrize('opening', [
    [frame(1, 'none')], [frame(1, 'gossip'), frame(2, 'gossip')]], ids=['straight away', 'from his list'])
def test_the_item_window_is_completed_and_the_reward_taken(driver, opening):
    frames = opening+[progress(3), progress(4), frame(5, 'reward'), frame(6, 'reward'), frame(7, 'none', completed=True),
                      frame(8, 'none', completed=True)]
    assert offers(frames, driver) == (QID,)
    said = [c.args[0] for c in driver.chat.call_args_list]
    assert said[-2:] == [COMPLETE_IF_READY, '/run GetQuestReward(0)']


def test_without_the_item_nothing_is_taken_and_he_remembers_asking(driver):
    frames = [frame(1, 'gossip'), frame(2, 'gossip')]+[progress(n) for n in range(3, 90)]
    with pytest.raises(LiveControlError, match='does not have'):
        offers(frames, driver)
    assert driver.last_offer_panel_checked is True
    assert not any('GetQuestReward' in c.args[0] for c in driver.chat.call_args_list)


def test_a_repeatable_one_counts_when_its_window_closes_and_only_once(driver, monkeypatch):
    assert {6547, 6581} <= repeatable_quests()
    monkeypatch.setattr(quest_offers, 'repeatable_quests', lambda: {QID})
    frames = [frame(1, 'none'), frame(2, 'reward'), frame(3, 'reward')]+[frame(n, 'none') for n in range(4, 200)]
    assert offers(frames, driver) == (QID,)
    assert dict(quest_history.with_history(frame(201, 'none')).quest_completions)[QID] is True


def test_the_chat_guard_lets_the_command_through():
    from wotlkbuddy.questing import interaction
    allowed = set(interaction._SPECIAL)
    assert all(c.isalnum() or c in allowed for c in COMPLETE_IF_READY)


class Bags:
    def __init__(self, held=1, opens=True):
        self.held, self.opens, self.seq, self.loot, self.said = held, opens, 0, None, []

    def chat(self, command):
        self.said.append(command)
        if command == '/use 2 7' and self.opens:
            self.loot = 1
        if command == '/run LootSlot(1)':
            self.loot, self.held = 0, 0

    def cap(self):
        self.seq += 1
        return NS(player=NS(guid='me', in_combat=False, dead=False), quests=(NS(quest_id=6543, title='The Warsong Reports'),),
                  merchant_open=False, dialog=None, sequence=self.seq, tracked_item_id=16783, tracked_item_count=self.held,
                  tracked_item_slot=(2, 7) if self.held else None, loot_open=bool(self.loot), loot_count=self.loot)


@pytest.mark.parametrize('bags,used,says', [
    (Bags(), 1, 'opened'), (Bags(held=0), 0, None), (Bags(opens=False), 1, 'still in the bags')])
def test_the_bundle_a_quest_gave_him_is_opened_once(monkeypatch, bags, used, says):
    monkeypatch.setattr(quest_containers, '_looked', set())
    logs, clock = [], iter(range(1000))
    for _ in range(2):
        quest_containers.open_quest_containers(cap=bags.cap, driver=bags, log=logs.append, sleep=lambda _: None,
                                               now=lambda: next(clock))
    assert bags.said.count('/use 2 7') == used and (says is None or says in logs[-1])


LUA = shutil.which('lua5.1')


@pytest.mark.skipif(LUA is None, reason='no Lua 5.1')
def test_lua_shows_every_finished_quest_in_turn():
    source = (Path(__file__).resolve().parents[1]/'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua').read_text()
    start = source.index('    if completionPage.at >= #completedIds')
    block = source[start:source.index('    -- Optional bounded inventory scan', start)]
    script = '''local clock, CAPACITY = 0, 6894
local GetTime = function() return clock end
local completionPage, completedIds, completionStates = {at=0, since=0}, {}, {}
for n = 1, 330 do completedIds[n] = n*7; completionStates[n*7] = 1 end
local got = {}
for frame = 1, 20 do
    clock = clock + 5
    local emitted, count, payloadBytes, rows = {[14]=true}, 1, 3000, 0
    local appendLine = function(row) rows = rows + 1; got[row] = true end
'''+block+'''    assert(rows <= 99)
end
local n = 0
for _ in pairs(got) do n = n + 1 end
assert(n == 329, n)'''
    done = subprocess.run([LUA, '-'], input=script, text=True,
                          capture_output=True)
    assert done.returncode == 0, done.stderr
