"""Quests with a time limit: taken only when he can go at once, and then nothing comes before them.

Live 20261231-235121: Apothecary Zamah gives 45 minutes to reach Thunder Bluff. He took it at the Crossroads on
handing in another, with two quests still to finish, and put it behind both of them and a third he took later.
"""
from functools import lru_cache
from time import monotonic, sleep as real_sleep


@lru_cache(maxsize=1)
def limits():
    """{quest id: seconds}"""
    from wotlkbuddy.questing.quest_requirements import load_quest_requirements
    try:
        return {q: row.time_allowed for q, row in load_quest_requirements().items() if row.time_allowed > 0}
    except (OSError, ValueError):
        return {}


def must_wait(quest_id):
    """Not to be taken yet: he has other quests to finish first."""
    from wotlkbuddy.questing.pace import finishing
    return quest_id in limits() and finishing()


def running(state, *, aside=()):
    """The quest in his log whose time is running, the shortest first, or None. aside: those he cannot do now."""
    return min((q for q in getattr(state, 'quests', ()) if q.quest_id in limits() and q.quest_id not in aside
                and not getattr(q, 'failed', False)), key=lambda q: limits()[q.quest_id], default=None)


def in_hand(args, state):
    """running(), without one he had to set aside: a way that is blocked, an enemy too strong."""
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
    from wotlkbuddy.questing.quest_priority import active_deferrals
    if running(state) is None:
        return None
    return running(state, aside={*active_delivery_deferrals(args, state),
                                 *active_deferrals(state, getattr(args, '_quest_deferrals', None))})


def next_step(args, profile, state, current):
    """(the quest against the clock, and itself when it can be handed in); (None, None) when nothing can be done for it."""
    from wotlkbuddy.questing.merchant import next_ready_profile_turnin
    from wotlkbuddy.questing.session_objectives import select_objective
    quest = in_hand(args, state)
    if quest is None:
        return None, None
    ready = next_ready_profile_turnin(profile, state, excluded=tuple(
        q.quest_id for q in state.quests if q.quest_id != quest.quest_id))
    if ready is None and getattr(select_objective(args, profile, state, current)[1], 'quest_id', None) != quest.quest_id:
        return None, None
    return quest, ready


def first(args, state, rank):
    """The ranking of his objectives with the one against the clock on top."""
    quest = in_hand(args, state) if rank is not None else None
    return rank if quest is None else lambda candidate: (candidate.quest_id != quest.quest_id, *rank(candidate))


def drop_failed(*, cap, driver, log, sleep=real_sleep, now=monotonic):
    """One whose time ran out can only be taken again once it is out of his log."""
    state = cap()
    if state.truncated or state.player.dead or state.player.in_combat:
        return
    for quest in state.quests:
        if quest.quest_id in limits() and getattr(quest, 'failed', False):
            log(f'Time ran out on {quest.title!r}: removing it from the quest log, so that he can take it again')
            driver.chat(f'/wbtabandon {quest.quest_id}')
            deadline = now()+6
            while now() < deadline and any(q.quest_id == quest.quest_id for q in cap().quests):
                sleep(.4)
