"""Keep working on the chosen quest until it is handed in.

Every interruption (a fight on the road, a rest, a blocked leg) starts a new
cycle, and each cycle used to run its optional errands before quest work, so
an errand that had come due won over the quest in progress: a flight path
pulled Tras away 32y from a hand-in, a trainer visit and potion runs pulled
him off others.

Once a quest is chosen, optional errands (flight paths, potion
top-ups, trainer and First Aid visits, hearth binding) wait until that quest
leaves the journal. The commitment ends early when he levels up (training
then comes first, as the operator asked) or when the quest is deferred as
blocked. Survival, combat, resting, repairs and bag space are never held back.
"""
from time import monotonic

from wotlkbuddy.questing.quest_priority import active_deferrals
from wotlkbuddy.questing.timed_quests import in_hand

# Standing at the objective, a level gained on the way in does not send him
# back to town first. Live 20261217-223612: he walked the tower circuit to 27
# yards from Captain Vachon, levelled on the last guard, and turned round for
# the trainer 880 yards away, never to come back that session.
CLOSE_HOLD_SECONDS = 300.
_close_to_objective = {}


def note_close_to_objective(guid):
    _close_to_objective[guid] = monotonic()


def close_to_objective(guid):
    stamp = _close_to_objective.get(guid)
    return stamp is not None and monotonic() - stamp < CLOSE_HOLD_SECONDS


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
    hurry = in_hand(args, state)
    if hurry is not None and memory.get(state.player.guid, {}).get('quest_id') != hurry.quest_id:
        remember_goal(args, state, hurry.quest_id, 'time limit')
    goal = memory.get(state.player.guid)
    if goal is None:
        return None
    quest = next((q for q in state.quests if q.quest_id == goal['quest_id']), None)
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
    from wotlkbuddy.questing.group_quests import not_for_him
    blocked = (quest is not None and not getattr(quest, 'complete', False) and goal['kind'] != 'hand-in'
               and not_for_him(goal['quest_id'], state.player.level)) or goal['quest_id'] in (*active_deferrals(state, getattr(args, '_quest_deferrals', None)),
                                   *active_delivery_deferrals(args, state))
    if (state.player.level != goal['level'] and quest is not None and not blocked
            and close_to_objective(state.player.guid)):
        goal['level'] = state.player.level  # finish it here; training next
    if quest is None or state.player.level != goal['level'] or blocked:
        memory.pop(state.player.guid, None)
        return None
    goal['title'] = quest.title
    return goal


TRAINING = 'Trainer and town visits'


def remember_trip(args, state, what):
    """He is on his way to the trainer: an interruption on the road does not end that trip.

    Live 20261227-044808: a third of the way down the Barrens road to Orgrimmar
    the trip was cut short, a quest giver back in Ashenvale was next in line,
    and he turned round for him.
    """
    memory = goal_memory(args)
    if memory is not None:
        memory['trip', state.player.guid] = {'what': what, 'announced': set()}


def end_trip(args, state):
    memory = goal_memory(args)
    if memory is not None:
        memory.pop(('trip', state.player.guid), None)


def errand_waits(args, state, errand, log=lambda _: None):
    """True when an optional errand must wait for the current goal, or for the trip he is on."""
    memory = goal_memory(args)
    trip = memory.get(('trip', state.player.guid)) if memory else None
    if trip is not None and errand != TRAINING:
        if errand not in trip['announced']:
            trip['announced'].add(errand)
            log(f'{errand} waits: he is on his way to {trip["what"]}')
        return True
    goal = current_goal(args, state)
    if goal is None:
        return False
    if errand not in goal['announced']:
        goal['announced'].add(errand)
        log(f'{errand} waits: finishing {goal["title"]!r} first')
    return True
