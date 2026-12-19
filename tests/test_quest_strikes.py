"""Live 20261219-073708: Arugal's Folly failed 43 cycles in a row while other quests waited."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.quest_priority import active_deferrals, rank_with_deferrals
from wotlkbuddy.questing.quest_strikes import STRIKES, strikes_for

BOOK = LiveControlError('No currently observed GameObject 1571 and no unvisited verified XML hotspots within 4000y')


def arlan(done=0, kills=()):
    quest = QuestRecord(422, 11, False, "Arugal's Folly",
                        (QuestObjective(1, False, 'item', f'Remedy of Arugal: {done}/1'),))
    return NS(player=NS(guid='p', level=15), quests=(quest,), truncated=False,
              action_spells=(), recent_kills=kills)


def fail(memory, state, exc=BOOK, logs=None, now=0.):
    with pytest.raises(LiveControlError):
        with strikes_for(state, 422, memory, log=(logs if logs is not None else []).append, now=lambda: now):
            raise exc


def test_five_failures_in_a_row_put_the_quest_behind_the_others_for_a_while():
    memory, logs = {}, []
    for _ in range(STRIKES - 1):
        fail(memory, arlan(), logs=logs)
    assert not active_deferrals(arlan(), memory) and '4/5' in logs[-1]
    fail(memory, arlan(), logs=logs)
    assert 422 in active_deferrals(arlan(), memory, now=lambda: 100.)
    assert 'other quests and hand-ins go first for 15 minutes' in logs[-1]
    assert not active_deferrals(arlan(), memory, now=lambda: 901.)       # then back to it


def test_progress_kills_success_and_fights_do_not_count_as_strikes():
    memory = {}
    for _ in range(STRIKES + 2):
        fail(memory, arlan(), exc=LiveControlError('Aggro/combat detected during encounter detour'))
    assert not memory
    for i in range(STRIKES + 2):                                           # the crypt: a kill each time
        fail(memory, arlan(kills=tuple((n, f'g{n}', 'Ancestor') for n in range(i + 1))))
    assert not active_deferrals(arlan(), memory)
    memory = {}
    for _ in range(STRIKES - 1):
        fail(memory, arlan())
    fail(memory, arlan(done=1))                                           # journal progress
    assert not active_deferrals(arlan(done=1), memory)
    memory = {}
    for _ in range(STRIKES - 1):
        fail(memory, arlan())
    with strikes_for(arlan(), 422, memory):
        pass                                                               # a clean attempt
    for _ in range(STRIKES - 1):
        fail(memory, arlan())
    assert not active_deferrals(arlan(), memory)


def test_a_set_aside_quest_ranks_last_not_out():
    from time import monotonic
    memory = {}
    for _ in range(STRIKES):
        fail(memory, arlan(), now=monotonic())          # ranking reads the real clock
    rank = rank_with_deferrals(lambda c: (0, c.level, 0, c.quest_id), arlan(), memory)
    assert rank(NS(quest_id=422, level=11)) > rank(NS(quest_id=447, level=12))
