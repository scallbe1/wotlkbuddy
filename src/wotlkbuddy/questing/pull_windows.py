"""Watching a patrol pass before a pull (the decision itself is fight_verdict.py).

A nearby creature is a potential add, not proof of server-linked aggro.
Two complete spatial samples can identify a conservative firing window.
All cast authorization still uses the exact live target.
"""
from math import hypot

from wotlkbuddy.combat import mob_roles

SAMPLE_SECONDS=.65
MIN_TARGET_SEPARATION=14.
MIN_PLAYER_CLEARANCE=20.
MAX_CLOSING_YARDS=1.5


def planar(a,b):
    return hypot(a.x-b.x,a.y-b.y)


def clearance(enemy,origin,chosen):
    return (planar(enemy.position,origin),planar(enemy.position,chosen.position))


def isolated_window(origin,chosen,before,after,unknown):
    """Return true only for stable, spatially separated potential adds.

    Never infer isolation from a vanished GUID, unknown creature, or a
    different floor alone. Stationary neighbors and departing patrols are
    distinct from creatures closing on the player or selected target.
    """
    if unknown or not before or not after:
        return False
    old={e.guid:e for e in before if e.health>0}
    new={e.guid:e for e in after if e.health>0}
    if old.keys()!=new.keys() or chosen.guid not in old or chosen.guid not in new:
        return False
    primary=new[chosen.guid]
    if primary.position.distance_to(old[chosen.guid].position)>2.:
        return False
    if not 17.<=primary.position.distance_to(origin)<=35.:
        return False
    for guid,mob in new.items():
        if guid==chosen.guid:
            continue
        earlier=old[guid]
        prior=clearance(earlier,origin,old[chosen.guid])
        current=clearance(mob,origin,primary)
        detection=mob_roles.detection_yards(mob.entry) or mob_roles.default_detection_yards()
        minimum=max(MIN_PLAYER_CLEARANCE,detection+3.)
        if min(prior[0],current[0])<minimum or min(prior[1],current[1])<MIN_TARGET_SEPARATION:
            return False
        if (current[0]<minimum+8. and prior[0]-current[0]>MAX_CLOSING_YARDS
                or current[1]<22. and prior[1]-current[1]>MAX_CLOSING_YARDS):
            return False
    return True


def guard_margins(origin,primary,enemies):
    """Signed distances outside the player detection and guard assist ranges."""
    # The low-health flee radius belongs to encounter assessment.
    # For the opener watch the immediate gap as the patrol departs.
    from wotlkbuddy.navigation.assist import helps
    assist=MIN_TARGET_SEPARATION+2.
    return {m.guid:(p-max(22.,(mob_roles.detection_yards(m.entry) or 20.)+3),
                    t-assist if helps(m.entry,primary.entry) else 99.)
            for m in enemies if m.guid!=primary.guid
            for p,t in (clearance(m,origin,primary),)}


def across_opening(before,after,origin,primary):
    """A patrol passing beside the mage can be closing without crossing aggro range."""
    a,b=before.position,after.position
    dx,dy=b.x-a.x,b.y-a.y
    speed2=dx*dx+dy*dy
    if speed2<.04 or planar(b,primary.position)<30 or planar(b,origin)>=planar(a,origin):
        return False
    # Closest point along the observed heading. Never extrapolate an opening
    # for a mob already inside the detection margin.
    t=max(0.,((origin.x-b.x)*dx+(origin.y-b.y)*dy)/speed2)
    nearest=hypot(b.x+t*dx-origin.x,b.y+t*dy-origin.y)
    return nearest>=(mob_roles.detection_yards(after.entry) or 20.)+2.


def distant_floor(mob,origin,primary):
    point=mob.position
    return (abs(point.z-origin.z)>6 and abs(point.z-primary.position.z)>6 and
            min(point.distance_to(origin),point.distance_to(primary.position))>10)


GAP_WATCH_SECONDS=12.


def strays(driver,mobs):
    """One of these has been seen moving, so the gap between them changes."""
    from wotlkbuddy.questing.isolation import _sightings
    seen=[_sightings(driver).get(m.guid) for m in mobs]
    return any(s is not None and s[2] for s in seen)


def watch_for_gap(state,chosen,first,*,driver,awareness,player_position,sleep,log,now):
    """(state, verdict, enemies) the moment they stand so that he takes the fight, else (state, None, ()).

    The operator 20261224, at Hillsbrad Fields: watch the paths of the guards
    and the patrols, and time the attack to pull one at a time.
    """
    from wotlkbuddy.combat.crowd_control import exact_hostile
    from wotlkbuddy.questing.fight_verdict import decide
    log(f'Watching {chosen.name or chosen.entry} for the moment it stands alone '
        f'(up to {GAP_WATCH_SECONDS:.0f}s)')
    started=now()
    while now()-started<GAP_WATCH_SECONDS:
        sleep(.2)
        state=awareness._fresh(state)
        if state.player.dead or state.player.in_combat or not exact_hostile(state,chosen):
            break
        where=player_position(state)
        if where.map_id!=first.map_id or where.position.distance_to(first.position)>.75:
            break
        state,enemies,unknown=awareness.survey(state,where,probe=False)
        target=next((m for m in enemies if m.guid==chosen.guid),None)
        if target is None:
            break
        verdict=decide(state,target,enemies,where,driver,unknown=unknown)
        if verdict.kind=='take':
            log(f'It stands apart after {now()-started:.0f}s; pulling now')
            return state,verdict,enemies
    return state,None,()


def time_guard_pull(state,chosen,enemies,first,*,awareness,player_position,sleep,log,departed=None,patrol_pair=None):
    """Watch local movement before budgeting a pair. Never authorize a cast here."""
    from wotlkbuddy.combat.crowd_control import exact_hostile
    fresh=getattr(awareness,'_fresh',None)
    if not callable(fresh) or len(enemies)<2:
        return state,enemies
    old={m.guid:m for m in enemies}
    prior=guard_margins(first.position,chosen,enemies)
    if not any(min(pair)<5 for pair in prior.values()):
        return state,enemies
    watching=set()
    baseline=old
    for tick in range(36):
        sleep(.22)
        state=fresh(state)
        if state.player.dead or state.player.in_combat or not exact_hostile(state,chosen):
            return state,None
        where=player_position(state)
        if where.map_id!=first.map_id or where.position.distance_to(first.position)>.75:
            return state,None
        state,observed,unknown=awareness.survey(state,where,probe=False)
        new={m.guid:m for m in observed}
        primary=new.get(chosen.guid)
        if (unknown or
                not primary or primary.entry!=chosen.entry or
                not exact_hostile(state,chosen) or state.player.in_combat):
            return state,None
        current=guard_margins(where.position,primary,observed)
        local=watching | {g for margins in (prior,current) for g,d in margins.items() if min(d)<5}
        if not local<=baseline.keys() or not local<=prior.keys() or not local<=current.keys():
            return state,None
        for g in local:
            if old[g].entry!=new[g].entry:
                return state,None
            # Measure world motion independently from relative separation.
            # A roaming target can walk past an entirely stationary guard.
            if (distant_floor(old[g],where.position,primary) and
                    distant_floor(new[g],where.position,primary) and
                    abs(new[g].position.z-where.position.z)>=abs(old[g].position.z-where.position.z)-.1):
                continue
            moved=new[g].position.distance_to(baseline[g].position)>.45
            target_moved=primary.position.distance_to(chosen.position)>.45
            if moved or (target_moved and min(prior[g][1],current[g][1])<5):
                if g not in watching:
                    mover=new[g] if moved else primary
                    log(f'Watching moving {getattr(mover,"name",None) or mover.entry} {mover.guid} '
                        f'near {chosen.name}, guard gap {current[g][1]+16:.1f}y')
                watching.add(g)
        if tick>=3 and patrol_pair and len(observed)==2 and patrol_pair==frozenset(
                (m.guid,m.entry) for m in observed):
            from wotlkbuddy.questing.encounter import nova_guard_group
            if len(nova_guard_group(state,primary,observed,where.position))==2:
                log('Both moving guards fit the rested mage budget, verifying the opener')
                return state,observed
        if not watching and tick>=3:
            return state,observed
        if watching and all(across_opening(old[g],new[g],where.position,primary) or
               min(*prior[g],*current[g])>=0 and
               all(b>=6 or b>=a-.2 for a,b in zip(prior[g],current[g])) for g in watching):
            if departed is not None:
                # Only an actually departing neighbor can be discounted from
                # the extended low-health assistance radius. Keep local guards.
                departed.update(g for g in watching
                    if new[g].position.distance_to(baseline[g].position)>.45
                    and current[g][1]>prior[g][1]+.2 and current[g][0]>=prior[g][0]
                    and current[g][1]>=1. and current[g][0]>=2.)
            log(f'Patrol clear for two observations near {chosen.name}, rechecking pull')
            return state,observed
        old,prior=new,current
    log('Patrol still overlaps the pull, reassessing from another position')
    return state,None


