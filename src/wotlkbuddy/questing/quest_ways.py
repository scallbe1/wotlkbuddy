"""How to do the open rows of a quest the loaded profile has no working plan for.

A zone profile can name a quest without defining it, define it with rows the
journal does not have, or not know it at all; then nothing was planned although
the realm's own tables say which creatures and objects serve each row. This
reads them (quest_ways.tsv, tools/extract_quest_ways.py) and gives the profile
one stage at a time: the kills, then what those or others drop, then what lies
about. The journal decides after every stage what is left.
"""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.profile import ObjectiveSpec, OrderStep, QuestSpec, Source

STAGES = ('kill', 'loot', 'pick', 'click')
KINDS = {'kill': 'KillMob', 'loot': 'CollectItem', 'pick': 'CollectItem', 'click': 'UseObject'}
ROW_KINDS = {'kill': ('monster', 'kill', 'killmob', 'event'), 'loot': ('item',), 'pick': ('item',),
             'click': ('object', 'gameobject', 'event', 'monster')}
JOURNAL_CUT = 90        # the addon sends this much of a row


class Way(NamedTuple):
    way: str
    entry: int
    count: int
    sources: tuple      # (entry, name) of the creatures, objects or merchants
    name: str


@lru_cache(maxsize=1)
def quest_ways():
    ways = {}
    for line in Path(__file__).with_name('quest_ways.tsv').read_text('utf-8').splitlines():
        if line and line[0] != '#':
            quest, way, entry, count, sources, name = line.split('\t')
            pairs = tuple((int(e), n) for e, _, n in (s.partition('=') for s in sources.split('|')))
            ways.setdefault(int(quest), []).append(Way(way, int(entry), int(count), pairs, name))
    return ways


def row_name(row):
    """The journal row without its count."""
    from wotlkbuddy.questing.combat import objective_progress
    text = row.description
    return (text.rpartition(':')[0] if objective_progress(text) else text).strip().casefold()


def way_for(row, ways, stage):
    name = row_name(row)
    return next((w for w in ways if w.way == stage and row.kind.lower() in ROW_KINDS[stage]
                 and (w.name.casefold() == name or (len(row.description) >= JOURNAL_CUT-1
                                                    and w.name.casefold().startswith(name[:60])))), None)


def spec_for(way, db, current):
    """The objective, from the sources with a spawn within reach; None without one."""
    from wotlkbuddy.questing.realm_execution import nearest_reach
    return nearest_reach(lambda radius: _spec_for(way, db, current, radius))


def _spec_for(way, db, current, radius):
    from wotlkbuddy.combat.mob_roles import realm_names
    from wotlkbuddy.questing.death_summons import summoner_points
    from wotlkbuddy.questing.realm_execution import creature_points
    from wotlkbuddy.questing.realm_object_spawns import object_search_points
    kind = 'gameobject' if way.way in ('pick', 'click') else 'mob'
    sources, points = [], []
    for entry, name in way.sources:
        found = (object_search_points(db, entry, current, radius=radius) if kind == 'gameobject'
                 else creature_points(db, entry, current, radius)
                 or summoner_points(entry, current, radius, lambda *at: creature_points(db, *at)))
        if found:
            sources.append(Source(kind, entry, name or realm_names().get(entry, '')))
            points.extend(found)
    if not sources:
        return None
    if kind == 'gameobject':
        # One name to confirm under the cursor: the one of the nearest object.
        near = min(points, key=lambda p: p.distance_to(current.position))
        name = next(s.name for s in sources if near in object_search_points(db, s.entry, current, radius))
        sources = [s for s in sources if s.name == name]
    points = tuple(sorted(set(points), key=lambda p: p.distance_to(current.position))[:40])
    return ObjectiveSpec(KINDS[way.way], way.entry, way.count, tuple(sources), points, way.name)


def plan(quest, db, current):
    """The objectives of the first stage with work left that he can reach, or None."""
    ways, rows = quest_ways().get(quest.quest_id, ()), [r for r in quest.objectives if not r.done]
    for stage in STAGES:
        found = tuple(s for r in rows if (w := way_for(r, ways, stage)) and (s := spec_for(w, db, current)))
        if found:
            return found
    return None


def plan_before_accepting(node, db, current):
    """Every row of a quest he does not have yet, or None when one has no way or is out of reach."""
    req = node.find('Requirements').attrib
    if int(req.get('SpecialFlags', 0)) & 2 or int(req.get('TimeAllowed', 0)) or int(req.get('RequiredPlayerKills', 0)):
        return None
    rows = [o for o in node.findall('Objectives/Objective')
            if int(o.get('entry', 0)) and int(o.get('entry')) != int(req.get('StartItem', 0))]
    specs = {}
    for stage in STAGES:
        for way in quest_ways().get(int(node.attrib['id']), ()):
            if way.way == stage and way.name not in specs and (spec := spec_for(way, db, current)):
                specs[way.name] = spec
    return tuple(specs.values()) if rows and len(specs) == len(rows) else None


def works(profile, state, quest, map_id):
    """The profile as it stands gives him something to do for this quest."""
    from wotlkbuddy.questing.active_objectives import next_active_collect_quest, next_active_kill_quest
    from wotlkbuddy.questing.gameobject_quests import next_active_gameobject_quest
    from wotlkbuddy.questing.kill_order import quest_comes_later
    qid = quest.quest_id
    definition = next((q for q in profile.quests if q.quest_id == qid), None)
    if definition is None:
        return False
    if quest_comes_later(definition, quest, state.player.level):
        return True         # it waits for a level, on purpose
    one = replace(profile, quests=(definition,), steps=tuple(s for s in profile.steps if s.quest_id == qid))
    try:
        if (next_active_kill_quest(one, state, map_id=map_id)
                or next_active_gameobject_quest(one, state, map_id=map_id)):
            return True
        collect = next_active_collect_quest(one, state, map_id=map_id)
    except LiveControlError:
        return True         # not a moment to judge it
    return collect is not None and (bool(collect.sources) or any(
        s.kind == 'vendor' for o in definition.objectives for s in o.sources))


def objective_steps(quest_id, title, specs):
    return tuple(OrderStep('objective', quest_id=quest_id, name=title, entry=o.entry, count=o.count,
                           objective_type=o.kind) for o in specs)


def lowest_droppers(profile, his_level=0):
    """The creatures of the quest's zone that drop an item, lowest levels first, not just those a profile names.

    Satyr Horns: the profile names six kinds of satyr up to level 30; the camp's
    level 25 Felsworn drop them too (live 20261227-002339). The operator: only in
    the same zone, and the lowest level ones. Those a profile names stay when they are not above his level:
    live 20261231-054609, at 10, only the level 6 and 7 Warriors were left for the Scarlet Insignia Rings, a
    thousand yards off, and not the level 8 and 9 ones at the camp he was going to anyway.
    """
    from wotlkbuddy.combat.mob_roles import realm_names
    from wotlkbuddy.navigation.crowd_model import load_crowd
    templates = load_crowd()[0]
    level = lambda e: templates[e].minlevel if e in templates else 0
    changed, quests = False, []
    for quest in profile.quests:
        ways, objectives = {w.entry: w for w in quest_ways().get(quest.quest_id, ()) if w.way == 'loot'}, []
        for o in quest.objectives:
            named = [s for s in o.sources if s.kind == 'mob']
            if o.kind == 'CollectItem' and named and o.entry in ways:
                found = [e for e, _ in ways[o.entry].sources]
                top = max(his_level, *map(level, found))
                keep = [s for s in named if level(s.entry) <= top]
                extra = [Source('mob', e, realm_names().get(e, '')) for e in found
                         if e not in {s.entry for s in named}]
                if (keep or extra) and (extra or len(keep) < len(named)):
                    o, changed = replace(o, sources=tuple(s for s in o.sources if s.kind != 'mob')
                                         + tuple(keep) + tuple(extra)), True
            objectives.append(o)
        quests.append(replace(quest, objectives=tuple(objectives)))
    return replace(profile, quests=tuple(quests)) if changed else profile


def with_quest_ways(profile, state, current, db, log=lambda _: None):
    """Give every open journal quest without a working plan the one the realm's tables make."""
    if getattr(state, 'truncated', True) or not getattr(db, 'path', None):
        return profile
    active = {q.quest_id for q in state.quests if not q.complete}
    mine = replace(profile, quests=tuple(q for q in profile.quests if q.quest_id in active))
    richer = {q.quest_id: q for q in lowest_droppers(mine, getattr(state.player, 'level', 0)).quests}
    profile = replace(profile, quests=tuple(richer.get(q.quest_id, q) for q in profile.quests))
    for quest in state.quests:
        if quest.complete or quest.quest_id not in quest_ways() or works(profile, state, quest, current.map_id):
            continue
        specs = plan(quest, db, current)
        if not specs:
            continue
        qid = quest.quest_id
        rest = tuple(s for s in profile.steps if s.quest_id != qid or s.kind.lower() != 'objective')
        profile = replace(profile, quests=tuple(q for q in profile.quests if q.quest_id != qid)
                          + (QuestSpec(qid, quest.title, specs),),
                          steps=rest+objective_steps(qid, quest.title, specs))
        log(f'{quest.title!r} ({qid}): planned from the realm data: '
            + ', '.join(f'{KINDS_SAID[o.kind]} {o.realm_journal_name}' for o in specs))
    return profile


KINDS_SAID = {'KillMob': 'kill for', 'CollectItem': 'collect', 'UseObject': 'use'}
