"""Quests that ask him to go and stand somewhere: walk there once that is all that is left.

Live 20261227-002339: with 12 of 12 Befouled Water Elementals killed, Stonetalon
Standstill still wanted the gazebo on Mystral Lake scouted, 98 yards away. No
profile lists such a row, so he walked off to the next quest with it unfinished.
"""
from functools import lru_cache
from pathlib import Path
from time import monotonic
from typing import NamedTuple

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import leap_quests

TRIES = 3
ASIDE_SECONDS = 3600.
WIDE, INSIDE = 20., 8.       # yards: a place this wide counts well before its middle; this far in he is surely in it


class ScoutPlace(NamedTuple):
    map_id: int
    position: Vec3
    reach: float


@lru_cache(maxsize=1)
def scout_places():
    text = Path(__file__).with_name('scout_places.tsv').read_text('utf-8')
    rows = (line.split('\t') for line in text.splitlines() if line and line[0] != '#')
    return {int(r[0]): ScoutPlace(int(r[1]), Vec3(*map(float, r[2:5])), float(r[5])) for r in rows}


def only_the_place_left(quest):
    rows = [r for r in quest.objectives if not r.done]
    return not quest.complete and bool(rows or not quest.objectives) and all(str(r.kind).lower() == 'event' for r in rows)


def pending_scouts(state, current, *, skip=()):
    """(yards, quest, place) of the places left to go to on this map."""
    from wotlkbuddy.questing.group_quests import not_for_him
    found = [(leap_quests.starts_at(q.quest_id, p, current).distance_to(current.position), q, p) for q in state.quests
             if (p := scout_places().get(q.quest_id)) and p.map_id == current.map_id and q.quest_id not in skip
             and not not_for_him(q.quest_id, state.player.level) and only_the_place_left(q)]
    return sorted(found, key=lambda f: f[0])


def first_inside(place, here, nav):
    """Where the way to it is first well inside the place; its middle when the place is small or the way unknown.

    Boulderslide Cavern counts from 45 yards: four of its Goggers stand farther in, round the middle.
    """
    if place.reach < WIDE or here.map_id != place.map_id:
        return place.position
    from wotlkbuddy.questing.escort_sweep import dense
    try:
        way = nav.find_path(place.map_id, here.position, place.position)
    except (OSError, RuntimeError, ValueError, TimeoutError):
        return place.position
    return next((p for p in dense(way) if p.distance_to(place.position) <= place.reach-INSIDE), place.position)


def comes_first(args, profile, state, current, errands):
    """The nearest errand at or below the level of his other work, or nearer than it; else None.

    errands: (yards, quest, whatever is to be returned).
    """
    from wotlkbuddy.questing.quest_batching import nearest_objective
    if not errands:
        return None
    work, nearest = nearest_objective(args, profile, state, current)
    level = next((q.level for q in state.quests if work is not None and q.quest_id == work.quest_id), None)
    return next((what for yards, quest, what in sorted(errands, key=lambda e: e[0])
                 if level is None or quest.level <= level or yards <= nearest), None)


def go_and_leap(quest, place, *, profile, cap, driver, nav, pid, log, db):
    from wotlkbuddy.live.world_position import verified_live_position
    position = lambda state: verified_live_position(state, pid=pid)[1]
    kw = dict(position=position, cap=cap, driver=driver, nav=nav, log=log)
    if not leap_quests.on_the_ledge(position(cap()), place):
        leap_quests.take_it_again(quest, place, profile=profile, db=db, pid=pid, **kw)
    from wotlkbuddy.professions.reach import walk_to
    where = position(cap())
    edge = leap_quests.lip(place, where, nav)
    if edge is not None and edge.distance_to(where.position) > 4.:
        walk_to(edge, cap=cap, driver=driver, nav=nav, pid=pid, log=log)
    leap_quests.leap(quest, place, **kw)


def maybe_run_scout(args, *, profile, state, current, cap, driver, nav, pid, report, log, walk=None, db=None):
    """Walk to a place a quest wants scouted; True when this cycle went to it."""
    from wotlkbuddy.professions.reach import walk_to
    from wotlkbuddy.questing.quest_priority import active_deferrals, quest_progress
    tried = args.__dict__.setdefault('_scout_tries', {})
    aside = args.__dict__.setdefault('_quest_deferrals', {})

    def count(tries):
        tried[key] = tries
        if tries >= TRIES:
            # Live 20270102-045825: given up here only, it was still 'the quest he can do' to the plan. Fourteen
            # others stayed put off for it, and he stood still.
            tried[key], aside[key] = 0, (monotonic()+ASIDE_SECONDS, state.player.level, quest_progress(quest))
            log(f'Scouting for {quest.title!r}: {TRIES} tries and not there; his other quests go first for an hour, or until he is a level higher')
    skip = active_deferrals(state, aside)
    found = comes_first(args, profile, state, current,
                        [(y, q, (q, p)) for y, q, p in pending_scouts(state, current, skip=skip)])
    if found is None:
        return False
    quest, place = found
    from wotlkbuddy.questing.goal_commitment import remember_goal
    remember_goal(args, state, quest.quest_id, 'objective', log)
    log(f'Scouting for {quest.title!r}: all that is left is to stand at ({place.position.x:.0f}, '
        f'{place.position.y:.0f}), {place.position.distance_to(current.position):.0f} yards away')
    key = (state.player.guid, quest.quest_id)
    middle = args.__dict__.setdefault('_scout_middle', set())      # the edge did not count
    try:
        if quest.quest_id in leap_quests.leaps():
            go_and_leap(quest, place, profile=profile, cap=cap, driver=driver, nav=nav, pid=pid, log=log, db=db)
        else:
            goal = place.position if key in middle else first_inside(place, current, nav)
            if goal != place.position:
                log(f'Scouting for {quest.title!r}: it counts from {place.reach:.0f} yards away; going no farther in than '
                    f'({goal.x:.0f}, {goal.y:.0f})')
            (walk or walk_to)(goal, cap=cap, driver=driver, nav=nav, pid=pid, log=log)
        latest = next((q for q in cap().quests if q.quest_id == quest.quest_id), None)
        done = latest is not None and latest.complete
    except LiveControlError:
        count(tried.get(key, 0) + .5)     # a fight on the way: twice as many goes
        raise
    tries = 0 if done else tried.get(key, 0) + 1
    middle.add(key)
    log(f'Scouting for {quest.title!r}: ' + ('done; the quest is complete' if done else
        f'he stands there and the journal has not changed (try {tries:.0f} of {TRIES})'))
    count(tries)
    report['active_objective'] = {'status': 'scouted' if done else 'scout_not_credited', 'quest_id': quest.quest_id}
    return True
