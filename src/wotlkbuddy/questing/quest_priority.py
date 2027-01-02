"""Deterministic ranking of independently authorized active quest objectives."""
from math import inf
from contextlib import contextmanager
from statistics import median
from time import monotonic
from wotlkbuddy.questing import trips
from wotlkbuddy.questing.combat import objective_progress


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
    if getattr(profile, 'zone_anchor_hint', None) is not None:
        return profile.zone_anchor_hint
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


def objective_travel_distance(profile,state,current,candidate):
    """Only objective coordinates, never pickup or reward locations."""
    origin=getattr(current,'position',None)
    if origin is None:
        return inf
    from wotlkbuddy.questing.quest_batching import vendor_objective_distance
    bought=vendor_objective_distance(profile,candidate,origin)
    if bought is not None:
        return bought
    steps=getattr(profile,'steps',())
    index=candidate.profile_step
    step=steps[index-1] if 0<index<=len(steps) else None
    if (step is not None and getattr(step,'kind',None)=='objective'
            and step.quest_id==candidate.quest_id):
        from wotlkbuddy.questing.quest_batching import objective_distance
        if hasattr(candidate,'sources') and candidate.sources:
            return objective_distance(profile,candidate,current,state)
        points=[p for q in profile.quests if q.quest_id==candidate.quest_id
                for spec in q.objectives
                if spec.kind==step.objective_type and spec.entry==step.entry
                for p in spec.hotspots]
        return min((trips.yards(origin,p) for p in points),default=inf)
    # Lightweight diagnostic candidates may omit a concrete objective step.
    points=[p for q in getattr(profile,'quests',()) if q.quest_id==candidate.quest_id
            for spec in q.objectives for p in getattr(spec,'hotspots',())]
    return min((trips.yards(origin,p) for p in points),default=inf)


def locality_band(distance):
    """Measured-distance buckets avoid oscillations among nearby quests."""
    if distance<=250:
        return 0
    if distance<=800:
        return 1
    if distance<=1500:
        return 2
    if distance<inf:
        return 3
    return 4


YARDS_PER_LEVEL=400.    # of walking that one level less is worth


def effort(distance,level):
    """Yards, a level counted in them: the lower quest first, but not at the other end of the world.

    Live 20261229-221338: 'lowest level first' alone took him from three quests in Thousand Needles
    to Ashenvale, Stonetalon and back up it, 45 minutes on foot, for quests one to three levels lower.
    """
    return distance+YARDS_PER_LEVEL*level


def quest_ranker(profile,state,current):
    """Finish the camp he is at, then the least walking, where a lower level is worth some.

    Work within 250 yards (locality band 0) comes first, lowest level first
    among it: one pass through a camp clears every quest there instead of
    leaving for an older quest and walking back later (the operator: gather
    and hand in quests efficiently while keeping the priorities). A nearby
    quest above his level does not jump the queue (Beren's Peril, level 21,
    still waits behind A Recipe For Death, level 12): those above him come last.
    """
    if not hasattr(state,'quests'):
        return None
    keys={q.quest_id:(q.level if isinstance(getattr(q,'level',None),int)
                     and q.level>0 else inf,-quest_progress(q)) for q in state.quests}
    def rank(candidate):
        distance=objective_travel_distance(profile,state,current,candidate)
        level,progress=keys.get(candidate.quest_id,(inf,0.))
        band=locality_band(distance)
        # Nearby camp first. Unknown objective locations go last.
        above=level>getattr(getattr(state,'player',None),'level',0)
        camp=band==0 and not above
        return (0 if camp else 2 if band==4 else 1,above,level if camp or band==4 else effort(distance,level),
                level,progress,distance,candidate.profile_step)
    return rank


DO={'monster':'kill ','item':'retrieve ','object':'use ','event':'go to the place: '}


def left_to_do(state,quest_id):
    """'; to do: retrieve Harpy Lieutenant Ring: 0/6', the first thing of the quest that is not done."""
    quest=next((q for q in getattr(state,'quests',()) if q.quest_id==quest_id),None)
    row=next((r for r in getattr(quest,'objectives',()) if not r.done and r.description.strip()),None)
    if row is None:
        return ''
    return f'; to do: {DO.get(row.kind.lower(),"")}{row.description.replace(" slain","")}'


def describe_priority(profile,state,current,selected):
    rank=quest_ranker(profile,state,current)
    if rank is None:
        return f'Quest priority: {selected.title}'
    with trips.on_foot():
        key=rank(selected)
    level,progress,distance,step=key[3:]
    band=locality_band(distance)
    from wotlkbuddy.questing.quest_notes import compared
    against=compared(level,getattr(getattr(state,'player',None),'level',None))
    locality=('nearby work','local work','regional work','distant / cross-zone work',
              'objective location unknown')[band]
    return (f'Quest priority: {selected.title!r} ({selected.quest_id}); '
            f'{locality}, level {level if level!=inf else "unknown"}{f" ({against})" if against else ""}, '
            f'journal progress {-progress:.0%}, '
            f'objective distance {f"{distance:.1f}y" if distance!=inf else "unknown"}, '
            f'profile step {step}; finish nearby work before distant travel '
            '(finish the zone based on current location, not loaded profile)'+left_to_do(state,selected.quest_id))
 

def combat_resources_ready(state):
    player=state.player
    resources=getattr(state,'resources',None)
    return bool(resources is not None and getattr(player,'max_health',0)>0
                and resources.max_mana>0 and player.health>=.90*player.max_health
                and resources.mana>=.80*resources.max_mana)


def deferral_evidence(state,exc):
    reason=str(exc).lower()
    return (('conjured consumable did not leave verified bag' in reason or
                (any(marker in reason for marker in ('resource-gated','health or mana too low',
                'mana too low','insufficient mana')) and not combat_resources_ready(state))),
            tuple(getattr(exc,'blockers',())),
            frozenset(getattr(state,'recent_kills',())))


def changed_blockers(state,evidence,driver,where,*,rows=None):
    if not evidence or not evidence[1]:
        return False
    _,blockers,previous_kills=evidence
    killed={guid for serial,guid,name in getattr(state,'recent_kills',())
            if (serial,guid,name) not in previous_kills}
    if any(guid in killed for _,guid,_ in blockers):
        changed=True
    elif rows is not None and where is not None:
        positions={m.guid:m for m in rows}
        changed=any(mid==where.map_id and guid in positions and
            (getattr(positions[guid],'health',None)==0 or
             positions[guid].position.distance_to(pos)>15)
            for mid,guid,pos in blockers)
    else:
        changed=False
    if changed and driver is not None:
        memo=getattr(driver,'rejected_encounters',{})
        for mid,guid,_ in blockers:
            memo.pop((mid,guid),None)
        hazards=getattr(driver,'dangerous_hunt_positions',None)
        if isinstance(hazards,list):
            hazards[:]=[(p,t) for p,t in hazards
                        if not any(p.distance_to(pos)<=1 for _,_,pos in blockers)]
    return changed


WHEN_NOTHING_ELSE=1e9        # after those set aside for a while, before those he cannot win yet


def active_deferrals(state,memory,*,now=monotonic,driver=None,where=None,rows=None):
    """Cooldowns of this character's unchanged unfinished quests, and those done when there is nothing else."""
    from wotlkbuddy.questing.death_summons import by_luck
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
        from wotlkbuddy.questing.encounter_readiness import capability_signature
        improved=len(record)>3 and capability_signature(state)!=record[3]
        evidence=record[4] if len(record)>4 else None
        improved=improved or bool(evidence and evidence[0] and combat_resources_ready(state))
        improved=improved or changed_blockers(state,evidence,driver,where,rows=rows)
        quest=journal.get(qid)
        if (quest is None or quest.complete or stamp>=expires
                or level!=old_level or quest_progress(quest)>progress or improved):
            memory.pop(key,None)
        else:
            active[qid]=expires
    return {**{q.quest_id:WHEN_NOTHING_ELSE for q in state.quests if not q.complete and by_luck(q)},**active}


def refresh_live_deferrals(state,where,driver,memory,log):
    if not isinstance(memory,dict) or not memory:
        return
    previous={key[1] for key in memory if key[0]==state.player.guid}
    rows=None
    awareness=getattr(driver,'awareness',None)
    # A quest set aside by failed attempts carries no blocker evidence
    # (record[4] is None): live 20261220-045740 stopped the run here.
    near=any(len(record)>4 and record[4] and any(mid==where.map_id and
             pos.distance_to(where.position)<=65 for mid,_,pos in record[4][1])
             for key,record in memory.items() if key[0]==state.player.guid)
    if near and awareness is not None and not state.player.dead and not state.player.in_combat:
        rows=awareness.read(state,where.position)
    active=active_deferrals(state,memory,driver=driver,where=where,rows=rows)
    reopened=previous-set(active)
    if reopened:
        log(f'Quest deferral refreshed: {sorted(reopened)} now eligible for reassessment')


def needs_rest_only(exc):
    """A refusal that only means 'drink first', not a blocked quest."""
    return 'resource-gated corridor pack' in str(exc).lower()


def rank_with_deferrals(rank,state,memory,*,now=monotonic):
    """Quests set aside go last, the one that has waited longest first; those he cannot win yet after them."""
    if rank is None:
        return None
    deferred=active_deferrals(state,memory,now=now)
    if not deferred:
        return rank
    def ranked(candidate):
        base=rank(candidate)
        if candidate.quest_id in deferred:
            return (3,deferred[candidate.quest_id],*base[1:])
        return (base[0],0.,*base[1:])
    return ranked


def remember_quest_deferral(state,quest_id,memory,exc,*,log=lambda _:None,now=monotonic,unworkable=False):
    """Record temporary obstruction only for a live unfinished quest."""
    if not isinstance(memory,dict):
        return
    quest=next((q for q in state.quests if q.quest_id==quest_id and not q.complete),None)
    if quest is None:
        return
    from wotlkbuddy.questing.encounter_readiness import CapabilityBlockedEncounter,capability_signature
    if needs_rest_only(exc):
        # Low mana is fixed by drinking, not by parking the quest.
        log(f'Quest {quest_id}: {exc}; no cooldown, resting and retrying')
        return
    # The operator: we are not here to defer quests, we are here to solve
    # problems. A blocked route, an elite in the way or an interrupted pull
    # is worked on again straight away from where he now stands (with what
    # the attempt learned: patrol sightings, rejected routes). Only a fight
    # he cannot win waits, and only until he can: a level, a new spell or
    # better gear, the blockers moving or dying, or progress on the quest.
    if not (unworkable or isinstance(exc,CapabilityBlockedEncounter)):
        log(f'Quest {quest_id}: problem: {exc}; working on it again now from here')
        return
    memory[(state.player.guid,quest_id)]=(inf,state.player.level,
        quest_progress(quest),capability_signature(state),deferral_evidence(state,exc),inf)
    log(f'Quest {quest_id}: {exc}; he cannot win this fight yet, so other quests go first '
        'until he levels, learns a spell, upgrades gear, or the blockers move')


@contextmanager
def defer_blocked_quest(state,quest_id,memory,*,log=lambda _:None,now=monotonic,capture=None):
    """Remember only verified temporary hunt failures, not telemetry/focus errors.

    Typed route obstructions always defer.  A recoverable hunt failure whose
    message matches the hunt-retry markers (partial mesh route, exhausted
    camp segments, no forward progress, …) also defers: repeating the same
    blocked objective every cycle is how a run idled with other profile
    quests still available.
    """
    from wotlkbuddy.questing.hunt_routes import (EncounterRouteUnavailable,
                                              recoverable_hunt_failure)
    from wotlkbuddy.live.control import LiveControlError, TaskInterrupted
    try:
        yield
    except (EncounterRouteUnavailable, LiveControlError) as exc:
        if not isinstance(exc, (EncounterRouteUnavailable,TaskInterrupted)) \
                and not recoverable_hunt_failure(exc):
            raise
        if isinstance(memory,dict):
            if callable(capture):
                latest=capture()
                if not latest.truncated and latest.player.guid==state.player.guid:
                    state=latest
            remember_quest_deferral(state,quest_id,memory,exc,log=log,now=now)
        raise

