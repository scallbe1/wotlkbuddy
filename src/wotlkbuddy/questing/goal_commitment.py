"""Keep working on the chosen quest until it is handed in.

Every interruption (a fight on the road, a rest, a blocked leg) starts a new
cycle, and each cycle used to run its optional errands before quest work, so
an errand that had come due won over the quest in progress: a flight path
pulled Tras away 32y from a hand-in, a trainer visit and potion runs pulled
him off others.

Once a quest is chosen, optional errands (flight paths, repairs, potion
top-ups, trainer and First Aid visits, hearth binding) wait until that quest
leaves the journal. The commitment ends early when he levels up (training
then comes first, as the operator asked) or when the quest is deferred as
blocked. Survival, combat, resting and bag space are never held back.
"""
from wotlkbuddy.questing.quest_priority import active_deferrals


def goal_memory(args):
    memory = getattr(args, '_goal_memory', None)
    return memory if isinstance(memory, dict) else None


def remember_goal(args, state, quest_id, kind, log=lambda _: None):
    memory = goal_memory(args)
    if memory is None or not quest_id:
        return
    owner = state.player.guid
    previous = memory.get(owner)
    memory[owner] = {'quest_id': quest_id, 'kind': kind, 'level': state.player.level,
                     'announced': previous.get('announced', set())
                     if previous and previous.get('quest_id') == quest_id else set()}
    if not previous or previous.get('quest_id') != quest_id:
        title = next((q.title for q in state.quests if q.quest_id == quest_id), quest_id)
        log(f'Current goal: {title!r} ({kind}); optional errands wait until it is handed in')
    # The in-game status shows the goal too (live 20261213-165915: on the
    # way to the Crate of Candles for Proving Allegiance it said only
    # 'Waiting for next goal').
    status = getattr(args, '_set_native_status', None)
    if callable(status):
        try:
            status('turnin' if kind == 'hand-in' else 'hunt', int(quest_id))
        except (OSError, ValueError, RuntimeError):
            pass


def current_goal(args, state):
    """The committed goal, or None once it is done, blocked or outlevelled."""
    memory = goal_memory(args)
    if memory is None:
        return None
    goal = memory.get(state.player.guid)
    if goal is None:
        return None
    quest = next((q for q in state.quests if q.quest_id == goal['quest_id']), None)
    blocked = goal['quest_id'] in active_deferrals(state, getattr(args, '_quest_deferrals', None))
    if quest is None or state.player.level != goal['level'] or blocked:
        memory.pop(state.player.guid, None)
        return None
    goal['title'] = quest.title
    return goal


def errand_waits(args, state, errand, log=lambda _: None):
    """True when an optional errand must wait for the current goal."""
    goal = current_goal(args, state)
    if goal is None:
        return False
    if errand not in goal['announced']:
        goal['announced'].add(errand)
        log(f'{errand} waits: finishing {goal["title"]!r} first')
    return True
