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


def test_five_failures_in_a_row_put_the_quest_behind_the_others():
    memory, logs = {}, []
    for _ in range(STRIKES - 1):
        fail(memory, arlan(), logs=logs)
    assert not active_deferrals(arlan(), memory) and '4/5' in logs[-1]
    fail(memory, arlan(), logs=logs)
    assert 422 in active_deferrals(arlan(), memory, now=lambda: 100.)
    assert 'all his other work goes first until he levels' in logs[-1]
    assert 422 in active_deferrals(arlan(), memory, now=lambda: 3600.)   # not back to it after a while
    older = arlan()
    older.player.level = 16
    assert not active_deferrals(older, memory, now=lambda: 3600.)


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


def test_of_two_set_aside_the_one_that_waited_longest_goes_first():
    from time import monotonic
    state = arlan()
    state.quests += (QuestRecord(447, 12, False, 'Other', ()),)
    memory, start = {}, monotonic()
    for quest_id, when in ((422, start), (447, start + 60)):
        for _ in range(STRIKES):
            with pytest.raises(LiveControlError):
                with strikes_for(state, quest_id, memory, now=lambda: when):
                    raise BOOK
    base = lambda c: (0, c.level, 0, c.quest_id)
    both = NS(quest_id=422, level=11), NS(quest_id=447, level=12)
    assert min(both, key=rank_with_deferrals(base, state, memory)).quest_id == 422
    memory.pop(('p', 422))
    for _ in range(STRIKES):
        with pytest.raises(LiveControlError):
            with strikes_for(state, 422, memory, now=lambda: start + 120):
                raise BOOK
    assert min(both, key=rank_with_deferrals(base, state, memory)).quest_id == 447


def test_an_attempt_that_ends_well_with_nothing_new_is_a_strike_too():
    """Live 20270101-065618: 'stage complete' 80 times in a row with the quest at 50%."""
    memory, logs = {}, []
    for _ in range(STRIKES):
        with strikes_for(arlan(), 422, memory, capture=arlan, log=logs.append):
            pass
    assert 422 in active_deferrals(arlan(), memory, now=lambda: 0.) and 'nothing new in the quest log' in logs[-1]
    memory = {}
    for _ in range(STRIKES):
        with strikes_for(arlan(), 422, memory, capture=lambda: arlan(done=1)):
            pass
    assert not memory
