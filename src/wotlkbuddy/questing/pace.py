"""Finish what he has before taking more, and leave a quest until he is well above it.

The operator 20261230: 'we really should complete quests instead of taking on more'; 'it's way better for us to
wait to do quests we KNOW we can do and put off harder quests until we are 4-5 levels above'. His own logs say
the same: he died a third as often on quests four to five levels below him, and those still pay in full.

steps() is the whole rule, tried from the top; the first with something to do counts until the next cycle:
(levels a quest must be below him, where from). 'log': quests he has, here, or at least two of them on the other
continent, any at all once it is down to harder ones. 'here': one to take on this continent. 'stage': one to take
over there, when the plan has him there at his level. 'any': wherever there is one. Only for a character with a
leveling plan.

Whoever has a quest and stands beside him is asked in every step (group_quests.takes): that costs no walk.
"""
from time import monotonic
from types import SimpleNamespace as NS


def well_below(level):
    """Levels a new quest is below him at best: four from 21, three at 17, one at 6, where a level is a much bigger step.

    Live 20270101-023137, level 17: two levels were 'well below', so he went for Baron Longshore (16) while
    Apothecary Zamah (15) was still to be had.
    """
    return min(4, round(level/6))


def steps(level):
    best = well_below(level)
    easy = max(best-1, 0)
    return ((easy, 'log'), (best, 'here'), (easy, 'here'), (easy, 'stage'),
            *((below, source) for below in range(easy-1, -3, -1) for source in ('log', 'here', 'stage')), (-2, 'any'))


SOON = 5                    # levels above him: taken from somebody beside him, and worked on when it is its turn.
                            # The operator 20270101: 'pick up quests we will do in the future opportunistically while
                            # we are handing in quests or doing personal maintenance'
SOONEST = 2                 # when his log fills up: only what he can do a level or two later
ROOM = 17                   # quests in his log; the last of its 25 places are for those he can do now
MOST_NAMES = 5              # of the quests he goes for, in the log
BESIDE_YARDS = 150.         # while he has work a new quest is only taken from somebody this near: the same town
_now = NS(room=True, below=None, levels={}, source=None, map_id=None, said=None, sent=frozenset(), along=frozenset(), misjudged=frozenset(), here=())


def reset():
    _now.below = _now.source = _now.map_id = _now.said = None
    _now.levels = {}
    _now.sent = _now.along = _now.misjudged = frozenset()
    _now.here = ()


def level_for(quest_id):
    """The level he has to be for this quest at the present step, or 0."""
    level = _now.levels.get(quest_id, 0)
    return level+_now.below if _now.below is not None and level > 0 else 0


def is_group_quest(quest_id):
    from wotlkbuddy.questing import group_quests
    return group_quests.is_group_quest(quest_id)


def soon(quest_id, level):
    quest_level = _now.levels.get(quest_id, 0)
    return _now.below is not None and 0 < quest_level <= level+(SOON if _now.room else SOONEST-max(well_below(level)-1, 0))


def step():
    return _now.below, _now.source


def finishing():
    """He has quests to finish: no walk to new ones."""
    return _now.source == 'log'


def next_map():
    return _now.map_id


def unfinished(state, waiting):
    from wotlkbuddy.questing.group_quests import not_for_him
    return [q for q in state.quests if not q.complete and q.quest_id not in waiting
            and not not_for_him(q.quest_id, state.player.level)]


def doable_here(profile, state, waiting):
    from wotlkbuddy.questing.crossing import workable
    return [q for q in unfinished(state, waiting) if workable(profile, NS(player=state.player, quests=(q,)))]


def doable_there(plan, state, map_id, waiting):
    """[(continent, those of his quests that can be worked on there)]"""
    from wotlkbuddy.questing.journal_profiles import executable
    from wotlkbuddy.questing.leveling_plan import loaded, profiles
    left = [q for q in unfinished(state, waiting) if q.quest_id not in _now.misjudged]
    found = {}
    for stage in plan.stages:
        if stage.map_id != map_id and left:
            sources = [loaded(p) for name, _ in stage.zones for p in profiles(name)]
            found.setdefault(stage.map_id, set()).update(
                q.quest_id for q in left if any(executable(s, q) and any(d.quest_id == q.quest_id for d in s.quests)
                                                for s in sources))
    return [(there, quests) for there, quests in found.items() if quests]


def settle(plan, profile, state, db, map_id, *, position=None, waiting=(), log=lambda _: None):
    """Choose the step for this cycle; the [(stage, quests to take)] that go with it.

    profile: with every quest of his log that can be worked on here."""
    from wotlkbuddy.questing.leveling_plan import quests_now
    from wotlkbuddy.questing.quest_metadata import metadata_for
    catalog = metadata_for(db)
    _now.levels = {**{i: rule.level for i, rule in getattr(catalog, 'items', dict)()},
                   **{q.quest_id: q.level for q in state.quests if getattr(q, 'level', 0)}}
    if _now.map_id == map_id and _now.sent:
        # He came for these: what cannot be done here after all is no reason to come again.
        _now.misjudged |= _now.sent-{q.quest_id for q in doable_here(profile, state, waiting)}
    _now.sent, _now.along, _now.room, _now.here = frozenset(), frozenset(), len(state.quests) < ROOM, ()
    from wotlkbuddy.questing.journal_profiles import hand_ins_there
    finished = {m: quests for m, quests in hand_ins_there(state, waiting).items() if m is not None and m != map_id}
    chosen = []
    easy = max(well_below(state.player.level)-1, 0)
    for below, source in steps(state.player.level):
        _now.below, _now.source, _now.map_id = below, source, map_id
        if source != 'log':
            stage, found = quests_now(plan, state, db, map_id, stay=source == 'here')
            if found and (source != 'stage' or stage is plan.stages[plan.at(state.player.level)]):
                _now.map_id, chosen = stage.map_id, [(stage, found)]
                break
            continue
        if here := doable_here(profile, state, waiting):
            _now.here = tuple((state.player.guid, state.player.level, q) for q in here)
            break
        # Quests are the reason to cross, those to hand in as well (the operator 20270101). One alone pays for a trip
        # of a quarter of an hour only when he has run out of easier ones here: Report to Anastasia is 110 XP.
        work = dict(doable_there(plan, state, map_id, waiting))
        there = [m for m in sorted({*work, *finished}) if len(work.get(m, ()))+len(finished.get(m, ())) > 1
                 or below < easy and m in work]
        if there:
            _now.map_id, _now.sent = there[0], frozenset(work.get(there[0], ()))
            _now.along = frozenset(finished.get(there[0], ()))
            break
    else:
        _now.below, _now.source, _now.map_id = None, None, None
        if finished:            # nothing at all is left here
            _now.below, _now.source, (_now.map_id, along) = -2, 'log', next(iter(finished.items()))
            _now.along = frozenset(along)
    say(state, map_id, waiting, log, catalog, {q for _, quests in chosen for q in quests})
    return chosen+offered_beside(plan, state, db, map_id, position)


def nothing_came_of_it(deferrals, log, *, now=monotonic):
    """He stayed for these quests and twice found nothing to do for them: the next ones, for an hour.

    Live 20270102-045825: one quest he could not get on with, fourteen put off for it, and he stood still.
    """
    from wotlkbuddy.questing.quest_priority import quest_progress
    stuck, _now.here = _now.here, ()
    for guid, level, quest in stuck:
        deferrals[guid, quest.quest_id] = now()+3600., level, quest_progress(quest)
    if stuck:
        log(f'Quest plan: nothing to do now for {", ".join(repr(q.title) for _, _, q in stuck)}; his other quests go first for an hour')
    return bool(stuck)


def say(state, map_id, waiting, log, catalog, new):
    from wotlkbuddy.questing.quest_notes import name_of
    held = sorted((q for q in state.quests if not q.complete and q.quest_id not in waiting and getattr(q, 'level', 0)
                   and not is_group_quest(q.quest_id)), key=lambda q: q.level)
    if _now.below is None:
        words = 'No quest left that he can do'
    elif _now.source != 'log':
        names = [name_of(q, catalog) for q in sorted(new, key=lambda q: (_now.levels.get(q, 0), q))]
        words = ((f'Easier quests first, level {state.player.level-_now.below} or lower' if held and _now.below > 0 else 'New quests')
                 + ('' if _now.map_id == map_id else ', on the other continent') + ': ' + ', '.join(names[:MOST_NAMES])
                 + (f' and {len(names)-MOST_NAMES} more' if len(names) > MOST_NAMES else ''))
        if held:
            words += f'. In his log and waiting: {len(held)} of level ' + ' and '.join(map(str, sorted({q.level for q in held})))
    else:
        names = ', '.join(f'{q.title!r}' for q in unfinished(state, waiting) if not _now.sent or q.quest_id in _now.sent)
        if _now.map_id != map_id:
            names = ', '.join(f'{q.title!r}' for q in state.quests if q.quest_id in _now.sent | _now.along)
        words = f'Finishing the quests he has first: {names}' if _now.map_id == map_id else (
            f'Going to the other continent for quests he has: {names}')
    from wotlkbuddy.questing.death_summons import by_luck
    lucky = [repr(q.title) for q in state.quests if not q.complete and not is_group_quest(q.quest_id) and by_luck(q)]
    if lucky:
        words += f'. Only when there is nothing else, as it takes a lucky kill: {", ".join(lucky)}'
    if words != _now.said:
        _now.said = words
        log(f'Quest plan: {words}')


def stands_beside(step, db, map_id, position):
    from wotlkbuddy.questing.npc_catalog import quest_giver_position
    at = step.world_position if step.giver_type == 'object' or db is None else quest_giver_position(
        db, step, map_id=map_id, origin=position, radius=BESIDE_YARDS)
    return at is not None and at.distance_to(position) <= BESIDE_YARDS


def offered_beside(plan, state, db, map_id, position):
    """[(stage, quests)] of those who stand beside him, in whatever zone of the plan they belong to."""
    from wotlkbuddy.questing.leveling_plan import open_quests
    if position is None:
        return []
    found, seen = [], set()
    for stage in plan.stages:
        if stage.map_id == map_id:
            new = open_quests(stage, state, db, SOON if _now.room else SOONEST, beside=lambda s: stands_beside(s, db, map_id, position))-seen
            seen |= new
            found += [(stage, new)]*bool(new)
    return found


def beside(profile, state, db, map_id, position):
    """The profile without quests to be taken from anybody he would have to walk to."""
    from dataclasses import replace
    return replace(profile, steps=tuple(s for s in profile.steps
                                        if s.kind != 'pickup' or stands_beside(s, db, map_id, position)))
