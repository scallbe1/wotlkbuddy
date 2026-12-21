"""Collect objectives a profile's <Quest> leaves out, filled in from the realm catalog.

The Mage class profile's Gathering Materials (1961) lists only the six
Dalaran Mana Gems, while the journal also asks for ten Linen Cloth. With one
objective against two journal rows nothing could be matched and the quest
was skipped every cycle ('CollectItem XML/journal objective count mismatch',
live 20261221-010933). An item the catalog ties to creatures drops from
those; one it ties to none (cloth drops from any humanoid) is collected from
the quest's other sources, where it drops along the way.
"""
from __future__ import annotations

from dataclasses import replace

_TOLD = set()   # (quest, item) already explained this run


def catalog_sources(node, entry):
    """(Source...) the catalog's QuestItemAssociation gives for this objective item."""
    from wotlkbuddy.questing.profile import Source
    for objective in node.findall('Objectives/Objective'):
        if objective.get('type') == 'collect_item' and int(objective.get('entry', 0)) == entry:
            return tuple(Source('mob', int(a.get('entry', 0)), a.get('name', ''))
                         for a in objective.findall('QuestItemAssociation')
                         if a.get('kind') == 'creature' and int(a.get('entry', 0)) > 0)
    return ()


def completed_spec(spec, node, log):
    """spec with every journal collect objective, in journal order, or None."""
    from wotlkbuddy.questing.capture_quests import objective_rows
    from wotlkbuddy.questing.profile import ObjectiveSpec
    rows = objective_rows(node)
    have = {o.entry: o for o in spec.objectives if o.kind == 'CollectItem'}
    if (not rows or len(rows) == len(spec.objectives)
            or any(o.kind != 'CollectItem' for o in spec.objectives)
            or not set(have) <= {entry for entry, _, _ in rows}):
        return None
    siblings = tuple(o for o in spec.objectives if o.sources)
    ordered = []
    for entry, count, name in rows:
        if entry in have:
            ordered.append(have[entry])
            continue
        sources = catalog_sources(node, entry)
        hotspots = ()
        if not sources and siblings:
            sources = tuple(dict.fromkeys(s for o in siblings for s in o.sources))
            hotspots = tuple(dict.fromkeys(h for o in siblings for h in o.hotspots))
        if not sources:
            return None
        ordered.append(ObjectiveSpec('CollectItem', entry, count, sources, hotspots))
        if (spec.quest_id, entry) not in _TOLD:
            _TOLD.add((spec.quest_id, entry))
            log(f'{spec.name}: the profile leaves out {name} x{count}; collecting it from '
                + ', '.join(sorted({s.name or str(s.entry) for s in sources})))
    return replace(spec, objectives=tuple(ordered))


def with_drop_objectives(profile, state, catalog, log=lambda _: None):
    """Fill in collect objectives the profile leaves out, for quests in the journal."""
    from wotlkbuddy.questing.profile import OrderStep
    records = getattr(catalog, 'records', None)
    if not records:
        return profile
    journal = {q.quest_id for q in state.quests if not q.complete}
    quests, steps, changed = list(profile.quests), list(profile.steps), False
    for i, spec in enumerate(quests):
        node = records.get(spec.quest_id)
        if spec.quest_id not in journal or node is None:
            continue
        filled = completed_spec(spec, node, log)
        if filled is None:
            continue
        quests[i], changed = filled, True
        listed = {s.entry for s in steps if s.kind == 'objective' and s.quest_id == spec.quest_id}
        last = max((n for n, s in enumerate(steps) if s.kind == 'objective'
                    and s.quest_id == spec.quest_id), default=None)
        for o in filled.objectives:
            if o.entry not in listed and last is not None:
                last += 1
                steps.insert(last, OrderStep('objective', quest_id=spec.quest_id, name=spec.name,
                                             entry=o.entry, count=o.count, objective_type='CollectItem'))
    return replace(profile, quests=tuple(quests), steps=tuple(steps)) if changed else profile
