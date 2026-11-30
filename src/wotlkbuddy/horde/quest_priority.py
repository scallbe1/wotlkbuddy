"""Deterministic ranking of independently authorized active quest objectives."""
from math import inf
from contextlib import contextmanager
from statistics import median
from time import monotonic
from wotlkbuddy.horde.combat import objective_progress


def quest_progress(quest):
    objectives=getattr(quest,'objectives',())
    if not objectives:
        return 0.
    ratios=[]
    for objective in objectives:
        parsed=objective_progress(objective.description)
        if objective.done:
            ratios.append(1.)
        elif parsed and parsed[1]>0:
            ratios.append(min(1.,max(0.,parsed[0]/parsed[1])))
        else:
            ratios.append(0.)
    return sum(ratios)/len(ratios)


PROFILE_ZONE_MAX_YARDS = 3000.0


def _zone_anchor(profile):
    """Median of every coordinate the profile declares (givers and hotspots).

    The median ignores outliers, so the profile's own zone defines the
    cluster; the one cross-zone quest cannot drag it away.
    """
    xs, ys = [], []
    for step in getattr(profile, 'steps', ()):
        pos = getattr(step, 'world_position', None)
        if pos is not None:
            xs.append(pos.x)
            ys.append(pos.y)
    for quest in getattr(profile, 'quests', ()):
        for spec in getattr(quest, 'objectives', ()):
            for point in getattr(spec, 'hotspots', ()):
                xs.append(point.x)
                ys.append(point.y)
    if not xs:
        return None
    return (median(xs), median(ys))


def zone_distance(profile, points):
    """Nearest hotspot distance from the profile's zone anchor; inf if unknown."""
    anchor = _zone_anchor(profile)
    if anchor is None or not points:
        return inf
    ax, ay = anchor
    return min(((point.x - ax) ** 2 + (point.y - ay) ** 2) ** 0.5
               for point in points)


def zone_farthest(profile, points):
    """Farthest point distance from the profile's zone anchor; inf if unknown."""
    anchor = _zone_anchor(profile)
    if anchor is None or not points:
        return inf
    ax, ay = anchor
    return max(((point.x - ax) ** 2 + (point.y - ay) ** 2) ** 0.5
               for point in points)


def zone_flag(profile, points):
    """0 = work inside the profile's zone; 1 = requires leaving the zone.

    Flagged when the FARTHEST point (objective hotspot or giver) lies beyond
    the zone cluster; the Tirisfal starter separates cleanly (every in-zone
    point <=1400y vs the cross-zone quest at 5550y). Unknown points stay 0 so
    a missing hotspot never fabricates a penalty.
    """
    distance = zone_farthest(profile, points)
    return 1 if distance != inf and distance > PROFILE_ZONE_MAX_YARDS else 0


def quest_hotspots(profile, quest_id):
    definitions = {q.quest_id: q for q in getattr(profile, 'quests', ())}
    definition = definitions.get(quest_id)
    points = []
    if definition is not None:
        for spec in getattr(definition, 'objectives', ()):
            points.extend(getattr(spec, 'hotspots', ()))
    # A pickup or turn-in giver far from the zone is exactly as much of a
    # leave-the-zone errand as a far objective (Conscript of the Horde:
    # kill in Tirisfal, walk 5km for the turn-in).
    for step in getattr(profile, 'steps', ()):
        if (getattr(step, 'kind', None) in ('pickup', 'turnin')
                and getattr(step, 'quest_id', None) == quest_id):
            pos = getattr(step, 'world_position', None)
            if pos is not None:
                points.append(pos)
    return points


def quest_ranker(profile,state,current):
    """Known lower levels first; then completion, XML hotspot distance, order.

    Distance is an estimate from declared hotspots, not a promise of a route.
    Use the same quest-wide rank for all its steps, preserving their order.
    Missing levels sort after known ones; missing hotspots sort last on ties.
    """
    if not hasattr(state,'quests'):
        return None
    origin=getattr(current,'position',None)
    keys={}
    for quest in state.quests:
        level=getattr(quest,'level',0)
        points=quest_hotspots(profile,quest.quest_id)
        distance=min((origin.distance_to(p) for p in points),default=inf) if origin is not None else inf
        keys[quest.quest_id]=(zone_flag(profile,points),
                              level if isinstance(level,int) and level>0 else inf,
                              -quest_progress(quest),distance)
    def rank(candidate):
        return (*keys.get(candidate.quest_id,(1,inf,0.,inf)),candidate.profile_step)
    return rank


def describe_priority(profile,state,current,selected):
    rank=quest_ranker(profile,state,current)
    if rank is None:
        return f'Quest priority: {selected.title}'
    zone,level,progress,distance,step=rank(selected)
    points=quest_hotspots(profile,selected.quest_id)
    zone_text=('zone work' if zone==0 else
               f'cross-zone work ({zone_farthest(profile,points):.0f}y from profile zone anchor)')
    return (f'Quest priority: {selected.title!r} ({selected.quest_id}); '
            f'{zone_text}, '
            f'level {level if level!=inf else "unknown"}, '
            f'journal progress {-progress:.0%}, '
            f'nearest XML hotspot {f"{distance:.1f}y" if distance!=inf else "unknown"}, '
            f'profile step {step}; finish the zone before cross-zone quests, then lower level first')


def active_deferrals(state,memory,*,now=monotonic):
    """Only retain cooldowns for this character's unchanged unfinished quests."""
    if not isinstance(memory,dict) or not hasattr(state,'player'):
        return {}
    owner=state.player.guid
    level=state.player.level
    journal={q.quest_id:q for q in state.quests}
    stamp=now()
    active={}
    for key,record in list(memory.items()):
        if key[0]!=owner:
            continue
        qid=key[1]
        expires,old_level,progress=record[:3]
        from wotlkbuddy.horde.encounter_readiness import capability_signature
        improved=len(record)>3 and capability_signature(state)!=record[3]
        quest=journal.get(qid)
        if (quest is None or quest.complete or stamp>=expires
                or level!=old_level or quest_progress(quest)>progress or improved):
            memory.pop(key,None)
        else:
            active[qid]=expires
    return active


def rank_with_deferrals(rank,state,memory,*,now=monotonic):
    if rank is None:
        return None
    deferred=active_deferrals(state,memory,now=now)
    if not deferred:
        return rank
    # All unblocked objectives outrank deferred ones. If all eligible
    # quests are deferred, retry the oldest cooldown under the existing
    # continuous route-wait and session budgets; never abandon the quest.
    def ranked(candidate):
        expires=deferred.get(candidate.quest_id)
        return (expires is not None,expires or 0.,*rank(candidate))
    return ranked


@contextmanager
def defer_blocked_quest(state,quest_id,memory,*,log=lambda _:None,now=monotonic):
    """Remember only verified temporary hunt failures, not telemetry/focus errors.

    Typed route obstructions always defer.  A recoverable hunt failure whose
    message matches the hunt-retry markers (partial mesh route, exhausted
    camp segments, no forward progress, …) also defers: repeating the same
    blocked objective every cycle is how a run idled with other profile
    quests still available.
    """
    from wotlkbuddy.horde.hunt_routes import (EncounterRouteUnavailable,
                                              recoverable_hunt_failure)
    from wotlkbuddy.live.control import LiveControlError
    try:
        yield
    except (EncounterRouteUnavailable, LiveControlError) as exc:
        if not isinstance(exc, EncounterRouteUnavailable) \
                and not recoverable_hunt_failure(exc):
            raise
        if isinstance(memory,dict):
            quest=next((q for q in state.quests if q.quest_id==quest_id and not q.complete),None)
            if quest is not None:
                from wotlkbuddy.horde.encounter_readiness import CapabilityBlockedEncounter,capability_signature
                duration=600. if isinstance(exc,CapabilityBlockedEncounter) else 120.
                record=(now()+duration,state.player.level,quest_progress(quest))
                if isinstance(exc,CapabilityBlockedEncounter):
                    record+= (capability_signature(state),)
                memory[(state.player.guid,quest_id)]=record
                log(f'Quest {quest_id}: temporary hunt obstruction; deprioritized for {duration:.0f}s while other objectives are available'
                    + ('; retry sooner on level or verified combat ability change' if len(record)>3 else ''))
        raise
