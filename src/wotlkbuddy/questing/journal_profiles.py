"""Supplement an active zone profile with source-backed accepted quests only."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from wotlkbuddy.questing.profile import faction_profiles, faction_tree_of, load_questing_profile
from wotlkbuddy.questing.quest_priority import _zone_anchor


@lru_cache(maxsize=128)
def cached_profile(path, mtime_ns, size):
    return load_questing_profile(path)


def candidate_profiles(primary, root):
    chosen = Path(primary.source_path).resolve()
    # Accepted quests can only come from the character's own faction tree.
    faction = faction_tree_of(chosen)
    paths = faction_profiles(faction, root) if faction is not None else []
    for path in dict.fromkeys(paths):
        if path.resolve() == chosen:
            continue
        try:
            stat = path.stat()
            yield cached_profile(path, stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError):
            continue


def executable(profile, quest):
    """A step this profile can carry out for the journal quest.

    A delivery-only quest (nothing to kill, use or collect) is never marked
    complete by the 3.3.5 client, and has no objective steps either: live
    20261220-213718, 'Border Crossings' (477, hand in at a Dalaran Crate)
    stayed 'no verified executable same-map source' all run. Its hand-in is
    the step, as delivery_readiness already allows.
    """
    from wotlkbuddy.questing.delivery_readiness import can_visit_receiver
    steps = [s for s in profile.steps if s.quest_id == quest.quest_id and s.supported]
    if quest.complete or (hasattr(quest, 'objectives') and can_visit_receiver(profile, quest)):
        return any(s.kind == 'turnin' for s in steps)
    return (any(s.kind == 'objective' for s in steps)
            and any(q.quest_id == quest.quest_id and q.objectives for q in profile.quests))


def spawn_anchor(db, map_id, entry, point):
    if not entry or point is None:
        return False
    try:
        return any(s.position.distance_to(point) <= 75 for s in db.find(entry, map_id, 100))
    except (OSError, ValueError, RuntimeError):
        return False


CONTINENTS = 0, 1
_there = {}             # quest id -> the continent of the one who takes it, for those that are not handed in on this one


def hand_ins_there(state, waiting=()):
    """{continent: his finished quests that are handed in there}"""
    found = {}
    for q in state.quests:
        if q.complete and q.quest_id in _there and q.quest_id not in waiting:
            found.setdefault(_there[q.quest_id], set()).add(q.quest_id)
    return found


def continent_of(source, quest, db, here):
    ends = [s.entry for s in source.steps if s.quest_id == quest.quest_id and s.kind == 'turnin' and s.supported]
    return next((m for m in CONTINENTS if m != here and any(db.find(e, m, 1) for e in ends)), None)


def hand_in_elsewhere(profile, quest, db, map_id):
    """Who takes this quest stands on the other continent: its giver here says nothing about that.

    Live 20270102-004400: 'Report to Anastasia' was taken in Sen'jin and is handed in in the Undercity. Her place
    there was looked for 2,305 yards away in the Barrens, and every try ended at once for twelve minutes.
    """
    ends = [s for s in profile.steps if s.quest_id == quest.quest_id and s.kind == 'turnin' and s.supported]
    try:
        return bool(ends) and not any(s.giver_type != 'npc' or db.find(s.entry, map_id, 1) for s in ends)
    except (OSError, ValueError, RuntimeError):
        return False


def same_map_evidence(profile, qid, db, map_id):
    # Do not silently interpret another continent's XML XYZ on this map.
    for s in profile.steps:
        if (s.quest_id == qid and s.kind in ('pickup', 'turnin')
                and s.giver_type == 'npc' and spawn_anchor(db, map_id, s.entry, s.world_position)):
            return True
    for q in profile.quests:
        if q.quest_id != qid:
            continue
        for o in q.objectives:
            entries = {s.entry for s in o.sources if s.kind == 'mob'}
            if o.kind == 'KillMob':
                entries.add(o.entry)
            if any(spawn_anchor(db, map_id, e, p) for e in entries for p in o.hotspots):
                return True
    return False


def merge_active_quest(primary, source, quest):
    qid = quest.quest_id
    # Only the already accepted quest's explicit objective and reward steps.
    # Keep the primary profile's vendors, unrelated order and service area.
    definitions = tuple(q for q in source.quests if q.quest_id == qid)
    actions = tuple(s for s in source.steps if s.quest_id == qid
                    and s.kind in ('objective', 'turnin'))
    return replace(primary,
        quests=tuple(q for q in primary.quests if q.quest_id != qid) + definitions,
        steps=tuple(s for s in primary.steps if s.quest_id != qid) + actions,
        zone_anchor_hint=_zone_anchor(primary))


def supplement_active_journal(primary, state, current, db, root, log):
    missing = {q.quest_id: q for q in state.quests if not executable(primary, q)}
    _there.clear()
    if not missing:
        return primary
    result = primary
    for source in candidate_profiles(primary, root):
        for qid, quest in list(missing.items()):
            if executable(source, quest) and same_map_evidence(source, qid, db, current.map_id):
                if hand_in_elsewhere(source, quest, db, current.map_id):
                    whole, source = source, replace(source, steps=tuple(
                        s for s in source.steps if s.quest_id != qid or s.kind != 'turnin'))
                    if not executable(source, quest):
                        _there[qid] = continent_of(whole, quest, db, current.map_id)
                        log(f'{quest.title!r} is handed in on the other continent; he takes it along when there is enough to do there')
                        missing.pop(qid)
                        continue
                result = merge_active_quest(result, source, quest)
                log(f'Cross-profile journal: quest {qid} restored from {source.name}')
                missing.pop(qid)
        if not missing:
            break
    if missing:
        log(f'Cross-profile journal: no verified executable same-map source for {sorted(missing)}; retained in journal')
    return result
