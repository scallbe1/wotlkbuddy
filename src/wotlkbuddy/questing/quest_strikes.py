"""Set a quest aside for a while after it fails the same way again and again.

Live 20261219-073708: Arugal's Folly failed 43 cycles in a row at the Dusty
Spellbooks ('No currently observed GameObject 1571 ...'), each in seconds,
until the run's 80 cycles were spent, while A Recipe For Death, The Dead
Fields and two hand-ins waited. The operator: 'I'd love for progression to
happen on quests if one of them is not possible somehow to complete.'

Each failed attempt at the selected quest is a strike; any journal progress
clears them, and so does a kill since the last attempt (clearing a camp on
the way down the Agamand crypt is progress). After STRIKES failures in a row with no progress the quest goes
to the back of the line until he levels, learns a spell or finds better gear,
or until nothing else is left to do. Live 20261226-031719: with fifteen minutes
back there, The Weaver took him off five councilmen six times, a thousand yards
each way, for one councilman a visit. Fights,
deaths, lost focus and a stop are not the quest's fault and are not counted.
"""
from __future__ import annotations

from contextlib import contextmanager
from math import inf
from time import monotonic

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.standstill import Standstill
from wotlkbuddy.questing.hunt_telemetry import HandInHere

STRIKES = 5
SET_ASIDE_SECONDS = 86400     # longer than a run
NOT_THE_QUEST = ('aggro', 'combat detected', 'in combat', 'lost focus', 'foreground', 'escape',
                 'dead', 'death', 'identity', 'telemetry', 'process changed')


def strike_key(owner, quest_id):
    # key[0] is never a player GUID, so deferral readers skip this record.
    return ('strikes', owner, quest_id)


def counts(exc):
    from wotlkbuddy.questing.quest_priority import needs_rest_only
    text = str(exc).lower()
    return not isinstance(exc, HandInHere) and not needs_rest_only(exc) and not any(word in text for word in NOT_THE_QUEST)


def record_strike(state, quest_id, memory, exc, *, log, now=monotonic):
    """Count one failed attempt; set the quest aside at STRIKES. True when set aside."""
    from wotlkbuddy.questing.quest_priority import quest_progress
    from wotlkbuddy.questing.encounter_readiness import capability_signature
    if not isinstance(memory, dict) or not counts(exc):
        return False
    quest = next((q for q in state.quests if q.quest_id == quest_id and not q.complete), None)
    if quest is None:
        return False
    owner, progress = state.player.guid, quest_progress(quest)
    kills = frozenset(guid for _, guid, _ in getattr(state, 'recent_kills', ()) or ())
    key = strike_key(owner, quest_id)
    count, before, killed = memory.get(key, (0, progress, kills))
    count = 1 if progress > before or kills - killed else count + 1
    count = STRIKES if isinstance(exc, Standstill) else count      # that one took minutes, not seconds
    memory[key] = (count, progress, kills)
    if count < STRIKES:
        log(f'Quest {quest_id}: attempt failed without progress ({count}/{STRIKES} before '
            'other quests go first for a while)')
        return False
    memory.pop(key, None)
    memory[(owner, quest_id)] = (now() + SET_ASIDE_SECONDS, state.player.level, progress,
                                 capability_signature(state), None, inf)
    log(f'Quest {quest_id} ({quest.title}): {count} failed attempts in a row with no progress '
        f'(last: {exc}); all his other work goes first '
        'until he levels, learns a spell or finds better gear')
    return True


def clear_strikes(state, quest_id, memory):
    if isinstance(memory, dict):
        memory.pop(strike_key(state.player.guid, quest_id), None)


@contextmanager
def strikes_for(state, quest_id, memory, *, capture=None, log=lambda _: None, now=monotonic):
    try:
        yield
    except LiveControlError as exc:
        latest = state
        if callable(capture):
            try:
                observed = capture()
                if not observed.truncated and observed.player.guid == state.player.guid:
                    latest = observed
            except (LiveControlError, OSError, ValueError):
                pass
        record_strike(latest, quest_id, memory, exc, log=log, now=now)
        raise
    else:
        if not callable(capture) or not ended_with_nothing(state, quest_id, capture, memory, log, now):
            clear_strikes(state, quest_id, memory)


def earned(before, after):
    """He killed something that paid: the head, or the one who carries it, comes with one of many (Verog: 3 in 100)."""
    xp = lambda s: (s.player.level, getattr(s, 'player_xp', None) or 0)
    return xp(after) > xp(before)


def ended_with_nothing(state, quest_id, capture, memory, log, now):
    """An attempt that ends well and leaves the quest log as it was is no progress either.

    Live 20270101-065618: 'stage complete' 80 times in a row, the quest at 50% before and after each, until the
    run ended; the hand-in of another quest waited all that time.
    """
    from wotlkbuddy.questing.quest_priority import quest_progress
    try:
        latest = capture()
    except (LiveControlError, OSError, ValueError):
        return False
    row = lambda s: next((q for q in s.quests if q.quest_id == quest_id and not q.complete), None)
    before, after = row(state), row(latest)
    if (latest.truncated or latest.player.guid != state.player.guid or before is None or after is None
            or quest_progress(after) > quest_progress(before) or earned(state, latest)):
        return False
    record_strike(latest, quest_id, memory, LiveControlError('it ended with nothing new in the quest log'), log=log, now=now)
    return True
