"""Supplement an active zone profile with source-backed accepted quests only."""
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from wotlkbuddy.questing.profile import load_questing_profile, native_profiles_root
from wotlkbuddy.questing.quest_priority import _zone_anchor


@lru_cache(maxsize=128)
def cached_profile(path, mtime_ns, size):
    return load_questing_profile(path)


def candidate_profiles(primary, root):
    paths = [native_profiles_root()/'Horde'/'Starter'/'Tirisfal-Glades-1-12.xml']
    root = Path(root).expanduser().resolve()
    if root.is_dir():
        paths.extend(sorted(root.glob('**/Horde/**/*.xml')))
    chosen = Path(primary.source_path).resolve()
    for path in dict.fromkeys(paths):
        if path.resolve() == chosen:
            continue
        try:
            stat = path.stat()
            yield cached_profile(path, stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError):
            continue


def executable(profile, quest):
    steps = [s for s in profile.steps if s.quest_id == quest.quest_id and s.supported]
    if quest.complete:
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
    if not missing:
        return primary
    result = primary
    for source in candidate_profiles(primary, root):
        for qid, quest in list(missing.items()):
            if executable(source, quest) and same_map_evidence(source, qid, db, current.map_id):
                result = merge_active_quest(result, source, quest)
                log(f'Cross-profile journal: quest {qid} restored from {source.name}')
                missing.pop(qid)
        if not missing:
            break
    if missing:
        log(f'Cross-profile journal: no verified executable same-map source for {sorted(missing)}; retained in journal')
    return result
