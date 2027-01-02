"""Do something else when a hand-in trip keeps stopping at the same place.

Live 20261222-174555: 69 trips in a row to the Dusty Shelf stopped beside the
same two Rot Hides 96 yards from the keep gate, about 65 minutes, while the
Hearthstone was ready the whole time. From the inn he had walked to that gate
without trouble half an hour earlier. Going round the camp comes first
(planned_route.crowd_route); this is for when that did not work either.
"""
from __future__ import annotations

import re
from time import monotonic

from wotlkbuddy.live.control import LiveControlError

SAME_PLACE_YARDS = 60.
TRIES = 3                   # stops at one place before he leaves it
NEARLY_THERE_YARDS = 70.    # this close he stays: the inn would undo the trip
SET_ASIDE_SECONDS = 600.
NOT_TAKEN_SECONDS = 3600.   # refused face to face: he is somewhere else by then, and would walk all the way back
A_PATROL = 'elite patrol'
REFUSED = 'turn-in not confirmed'
NO_WAY = '(partial path)'   # the walking mesh does not get there at all


def note_stuck_trip(state, exc, *, driver, quest_id, capture, log, pid=None, spawns=None, profile=None,
                    deferrals=None, position=None, now=monotonic, **_):
    """Count a stopped hand-in trip; at TRIES in one place, leave it. True when he did."""
    trips = getattr(driver, 'stuck_trips', None)
    if not isinstance(trips, dict) or profile is None or state.player.dead or state.player.in_combat:
        return False
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.questing.quest_batching import receiver_position
    from wotlkbuddy.questing.return_turnin import turnin_destination
    position = position or (lambda snap: verified_live_position(snap, pid=pid))
    try:
        _, where = position(state)
        # receiver_position also knows objects: the Dusty Shelf takes a hand-in.
        goal = receiver_position(profile, quest_id) or turnin_destination(
            profile, spawns, quest_id, where.map_id, where.position)[1]
    except (LiveControlError, OSError, ValueError, RuntimeError):
        return False
    cornered = NO_WAY in str(exc) and not no_way_there(driver, where.position, quest_id)
    if NO_WAY in str(exc) and not cornered:
        # Live 20261229-001606: no way up to Freewind Post, and he left the place he stood at
        # by Hearthstone and by teleport, where three other quests waited.
        return set_aside(state, quest_id, deferrals, log, now)
    count, place = trips.get(quest_id, (0, where.position))
    count = count + 1 if place.distance_to(where.position) <= SAME_PLACE_YARDS else 1
    trips[quest_id] = (count, where.position)
    if count < TRIES and not cornered or goal.distance_to(where.position) <= NEARLY_THERE_YARDS:
        return False
    trips.pop(quest_id)
    if A_PATROL in str(exc):
        # Live 20261229-053000: an elite walked its round between him and Wizlo. Three times he left
        # for Orgrimmar and came back twenty minutes later; between two rounds the way is free.
        return set_aside(state, quest_id, deferrals, log, now)
    driver.no_way_from = None
    log(f'Quest {quest_id}: ' + (f'no way from here to any of {TRIES} goals; ' if cornered else
        f'{count} trips in a row stopped within {SAME_PLACE_YARDS:.0f} yards of here; ') + 'leaving this spot')
    if start_over_from_the_inn(state, where, goal, driver=driver, spawns=spawns, capture=capture,
                               position=position, log=log):
        return True
    from wotlkbuddy.questing.teleport import leave_stuck_place
    if leave_stuck_place(state, where, driver=driver, capture=capture, position=position, log=log):
        return True
    return set_aside(state, quest_id, deferrals, log, now)


def no_way_there(driver, here, quest_id):
    """The trouble is that one goal. False once three goals have no way from here: then it is this place."""
    place, goals = getattr(driver, 'no_way_from', None) or (here, set())
    if place.distance_to(here) > SAME_PLACE_YARDS:
        place, goals = here, set()
    driver.no_way_from = place, goals | {quest_id}
    return len(goals | {quest_id}) < TRIES


def start_over_from_the_inn(state, where, goal, *, driver, spawns, capture, position, log):
    from wotlkbuddy.questing.hearth import HearthRideUnavailable, ride_hearthstone
    from wotlkbuddy.questing.hearth_travel import bound_anchor
    memory = getattr(driver, 'hearth_memory', None)
    hearth = getattr(state, 'hearth', None)
    if not isinstance(memory, dict) or hearth is None or hearth.cooldown_remaining != 0:
        log('Hearthstone not ready: cannot start over from the inn')
        return False
    resolved = bound_anchor(state, where, memory, spawns)
    if resolved is None or resolved[1].distance_to(where.position) <= SAME_PLACE_YARDS:
        log('Hearthstone: no known inn elsewhere on this map to start over from')
        return False
    entry, anchor = resolved
    memory.update(bind_entry=entry, bind_map=where.map_id)
    try:
        ride_hearthstone(dest=anchor, memory=memory, capture=capture, driver=driver,
                         world_position=position, log=log, blocked_route=True,
                         planned_bind=(hearth.bind_name or '').strip().casefold(), why='he cannot get on from here')
    except HearthRideUnavailable as exc:
        log(f'Starting over from the inn: {exc}')
        return False
    except LiveControlError as exc:
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise
        log(f'Starting over from the inn: {exc}')
        return False
    terrain = getattr(driver, 'hunt_terrain', None)
    if hasattr(terrain, 'anchors'):
        terrain.anchors.clear()
    log('Starting over from the inn, by the way he knows')
    return True


def note_refusal(state, exc, *, driver, quest_id, deferrals, log, now=monotonic):
    """A hand-in that failed twice for the same reason: other work goes first.

    Live 20261229-024233: Test of Faith was asked for 253 times, eighty minutes long. Each
    time it happens again after a wait the wait is twice as long. Live 20270102-004400: six times
    in three minutes the same hand-in ended at once, with three others ready.
    """
    if state.player.dead or state.player.in_combat:
        return False
    refusals = driver.__dict__.setdefault('refused_hand_ins', {}) if hasattr(driver, '__dict__') else {}
    reason = REFUSED if REFUSED in str(exc) else re.sub(r'-?\d+(?:\.\d+)?', '', str(exc))
    before, count = refusals.get(quest_id, (reason, 0))
    count = count+1 if before == reason else 1
    refusals[quest_id] = reason, count
    if count < 2:
        return False
    return set_aside(state, quest_id, deferrals, log, now, seconds=(
        NOT_TAKEN_SECONDS if reason == REFUSED else SET_ASIDE_SECONDS) * 2**min(count - 2, 6))


def set_aside(state, quest_id, deferrals, log, now, seconds=SET_ASIDE_SECONDS):
    """His other work goes first for a while: another ready hand-in, or new quests.

    Live 20261226-220547: with one hand-in and nothing else ready he ran at the
    same spot until the operator stopped him, with quests for him in the Barrens.
    """
    owner = state.player.guid
    others = [q for q in state.quests if q.complete and q.quest_id != quest_id
              and (not isinstance(deferrals, dict) or deferrals.get((owner, q.quest_id), 0) <= now())]
    if not isinstance(deferrals, dict):
        return False
    deferrals[(owner, quest_id)] = now() + seconds
    log(f'Quest {quest_id}: {repr(others[0].title) if others else "his other work"} goes first '
        f'for {seconds/60:.0f} minutes')
    return True
