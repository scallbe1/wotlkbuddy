"""Live 20261212-145837: 32y from Gunther Arcanus with Return the Book complete,
a flight-path errand won the next cycle and walked Tras 1080y away."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.goal_commitment import current_goal, errand_waits, remember_goal


def state(level=18, quests=((366, True),)):
    return NS(player=NS(guid='g', level=level),
              quests=tuple(NS(quest_id=q, complete=c, title=f'Q{q}') for q, c in quests))


def test_errands_wait_until_the_goal_is_handed_in():
    args, logs = NS(_goal_memory={}, _quest_deferrals={}), []
    remember_goal(args, state(), 366, 'hand-in', logs.append)
    assert errand_waits(args, state(), 'Flight path discovery', logs.append)
    assert errand_waits(args, state(), 'Flight path discovery', logs.append)
    assert sum('Flight path discovery waits' in line for line in logs) == 1  # said once
    assert not errand_waits(args, state(quests=()), 'Flight path discovery')  # handed in


def test_a_level_up_ends_the_goal_so_training_can_run():
    args = NS(_goal_memory={}, _quest_deferrals={})
    remember_goal(args, state(), 366, 'objective')
    assert not errand_waits(args, state(level=19), 'Trainer and town visits')
    assert current_goal(args, state()) is None


def test_a_blocked_goal_releases_the_errands():
    args = NS(_goal_memory={}, _quest_deferrals={('g', 366): (10**12, 18, 0.)})
    remember_goal(args, state(quests=((366, False),)), 366, 'objective')
    assert not errand_waits(args, state(quests=((366, False),)), 'Repairs and potion restock')


def test_manual_runs_without_a_session_never_wait():
    assert not errand_waits(NS(), state(), 'Flight path discovery')
