"""Finish what he has before taking more, and leave a quest until he is well above it.

The operator 20261230: 'we really should complete quests instead of taking on more'; 'it's way better for us to
wait to do quests we KNOW we can do and put off harder quests until we are 4-5 levels above'. His own logs say
the same: he died a third as often on quests four to five levels below him, and those still pay in full.

STEPS is the whole rule, tried from the top; the first with something to do counts until the next cycle:
(levels a quest must be below him, where from). 'log': quests he has, here, or at least two of them on the other
continent, any at all once it is down to two levels. 'here': one to take on this continent. 'stage': one to take over there, when the plan has him there at
his level. 'any': wherever there is one. Only for a character with a leveling plan.
"""
from types import SimpleNamespace as NS

STEPS = ((3, 'log'), (4, 'here'), (3, 'here'), (3, 'stage'),
         *((below, source) for below in (2, 1, 0, -1, -2) for source in ('log', 'here', 'stage')), (-2, 'any'))
BESIDE_YARDS = 80.          # while he has work a new quest is only taken from somebody this near
_now = NS(below=None, levels={}, source=None, map_id=None, said=None, sent=frozenset(), misjudged=frozenset())


def reset():
    _now.below = _now.source = _now.map_id = _now.said = None
    _now.levels = {}
    _now.sent = _now.misjudged = frozenset()


def level_for(quest_id):
    """The level he has to be for this quest at the present step, or 0."""
    level = _now.levels.get(quest_id, 0)
    return level+_now.below if _now.below is not None and level > 0 else 0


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


def settle(plan, profile, state, db, map_id, *, waiting=(), log=lambda _: None):
    """Choose the step for this cycle; the (stage, quests to take) that go with it.

    profile: with every quest of his log that can be worked on here."""
    from wotlkbuddy.questing.leveling_plan import quests_now
    from wotlkbuddy.questing.quest_metadata import metadata_for
    catalog = metadata_for(db)
    _now.levels = {**{i: rule.level for i, rule in getattr(catalog, 'items', dict)()},
                   **{q.quest_id: q.level for q in state.quests if getattr(q, 'level', 0)}}
    if _now.map_id == map_id and _now.sent:
        # He came for these: what cannot be done here after all is no reason to come again.
        _now.misjudged |= _now.sent-{q.quest_id for q in doable_here(profile, state, waiting)}
    _now.sent = frozenset()
    chosen = None
    for below, source in STEPS:
        _now.below, _now.source, _now.map_id = below, source, map_id
        if source != 'log':
            stage, found = quests_now(plan, state, db, map_id, stay=source == 'here')
            if found and (source != 'stage' or stage is plan.stages[plan.at(state.player.level)]):
                _now.map_id, chosen = stage.map_id, (stage, found)
                break
            continue
        if doable_here(profile, state, waiting):
            chosen = quests_now(plan, state, db, map_id, stay=True)      # from whoever stands beside him
            break
        there = [found for found in doable_there(plan, state, map_id, waiting) if len(found[1]) > 1 or below < 3]
        if there:
            (_now.map_id, _now.sent), chosen = there[0], (None, frozenset())
            break
    else:
        _now.below, _now.source, _now.map_id = None, None, None
    say(state, map_id, waiting, log)
    return chosen


def say(state, map_id, waiting, log):
    if _now.below is None:
        words = 'No quest left that he can do'
    elif _now.source != 'log':
        words = ('The quests he has are done or still too hard; taking new ones '
                 + (f'at least {_now.below} levels below him' if _now.below > 0 else 'of about his level'))
    else:
        names = ', '.join(f'{q.title!r}' for q in unfinished(state, waiting) if not _now.sent or q.quest_id in _now.sent)
        words = f'Finishing the quests he has first: {names}' if _now.map_id == map_id else (
            f'Going to the other continent to finish quests he has: {names}')
    if words != _now.said:
        _now.said = words
        log(f'Quest plan: {words}')


def beside(profile, state, db, map_id, position):
    """The profile without quests to be taken from anybody he would have to walk to."""
    from dataclasses import replace
    from wotlkbuddy.questing.npc_catalog import quest_giver_position

    def near(step):
        at = step.world_position if step.giver_type == 'object' or db is None else quest_giver_position(
            db, step, map_id=map_id, origin=position, radius=BESIDE_YARDS)
        return at is not None and at.distance_to(position) <= BESIDE_YARDS
    return replace(profile, steps=tuple(s for s in profile.steps if s.kind != 'pickup' or near(s)))
