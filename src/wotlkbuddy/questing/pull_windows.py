"""Bounded live observation of independent ranged pull opportunities.

A nearby creature is a potential add, not proof of server-linked aggro.
Two complete spatial samples can identify a conservative firing window.
All cast authorization still uses the exact live target.
"""
from math import hypot

from wotlkbuddy.combat import mob_roles

# Two observation budgets per target: the first keeps the firing-position
# 20261217-012941 selected Maggot Eye 33.2y away and 3.3y above, then watched
# from a firing position for an isolated pull across twelve cycles -- waiting
# for a stationary quest NPC to leave its house while a patrol kept moving.
PATROL_PATIENCE_GIVEUP=2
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


def observe_patrol_window(state,chosen,enemies,first,*,awareness,fresh,player_position,sleep,log,memory=None):
    """Reuse the same firing position while a nearby moving add clears it."""
    from wotlkbuddy.combat.crowd_control import exact_hostile
    from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
    previous=tuple(enemies)
    watching=False
    for _ in range(12):
        sleep(SAMPLE_SECONDS)
        state=fresh(state)
        where=player_position(state)
        if (state.player.in_combat or state.player.dead or where.map_id!=first.map_id
                or where.position.distance_to(first.position)>.75):
            return state,None,False
        state,observed,unknown=awareness.survey(state,where,probe=False)
        if state.player.in_combat or not exact_hostile(state,chosen) or unknown:
            return state,None,False
        old={e.guid:e for e in previous}
        if any(unwinnable_enemy(state.player,e) for e in observed):
            return state,None,False
        if {e.guid for e in observed}!=old.keys():
            # A patrol walking in or out of view: the window changed again.
            return state,*patience_spent(state,chosen,observed,memory,log)
        if isolated_window(where.position,chosen,previous,observed,unknown):
            return state,observed,True
        primary=next(e for e in observed if e.guid==chosen.guid)
        if primary.position.distance_to(chosen.position)>2:
            return state,*patience_spent(state,chosen,observed,memory,log)
        moving=any(e.guid!=chosen.guid and e.position.distance_to(old[e.guid].position)>.75
                   for e in observed)
        if not moving and not watching:
            # No observed patrol movement: ordinary group assessment can proceed.
            unchanged=all(e.position.distance_to(old[e.guid].position)<=.75
                          and e.health==old[e.guid].health and e.level==old[e.guid].level
                          and e.classification==old[e.guid].classification for e in observed)
            return state,observed if unchanged else None,False
        if not watching:
            log('Patrol moving near selected guard; watching from current firing position for an isolated pull')
        watching=True
        previous=tuple(observed)
    # Out of samples with a patrol still moving.
    return state,*patience_spent(state,chosen,observed,memory,log)


def patience_spent(state,chosen,observed,memory,log):
    """(enemies, True) to take the pull now, or (None, False) to keep waiting.

    Everything nearby is ordinary and winnable here -- an unknown or an
    unwinnable creature returns earlier -- so repeated patience has stopped
    buying safety and is only buying time. Every failed window counts, not
    only a watch that ran out of samples: live 20261217-230938, a Scarlet
    Zealot 30 yards off the tower circuit with a patrol walking in and out of
    view ended each watch early, and 'pull window changed' repeated for a
    minute and a half without the count ever reaching two.
    """
    if memory is None:
        return None,False
    key=str(chosen.guid)
    attempts=memory.get(key,0)+1
    if attempts>=PATROL_PATIENCE_GIVEUP:
        memory.pop(key,None)
        log('Patrol has not isolated this target twice; taking the pull '
            'with what is nearby -- everything here is winnable and '
            'waiting has not moved the patrol')
        return tuple(observed),True
    memory[key]=attempts
    return None,False


def group_instead_of_waiting(player,resources,position,chosen,enemies,quest_entries=()):
    """Ask whether the group as it stands is a fight worth taking.

    The isolated window is one tactic, not a precondition. Sean: two enemies at
    or below the Mage''s level are usually safe, especially with the healer
    sheeped first -- the opener already prefers that sheep. Waiting for a patrol
    to separate was the only option offered, so live 20261217-141734 in front of
    Captain Vachon produced thirteen 'independent pull window changed' stops in
    seven minutes while the fight it could already win sat there.
    """
    from wotlkbuddy.questing.encounter import assess_encounter
    if resources is None or getattr(player,'dead',False) or getattr(player,'in_combat',False):
        return None
    pack=tuple(enemies)
    if len(pack)<2:
        return None
    plan=assess_encounter(player,resources,position,chosen,pack,quest_entries)
    return plan if plan.allowed else None


def alone_by_inventory(state,chosen,observed,where,driver,log):
    """The camp inventory says nobody else joins: pull him alone now.

    Live 20261219-021955: with the crypt cleared, Captain Dargol stood alone in
    his chamber 30 yards away, but Ancestors wandering 16-39 yards from him
    (other rooms, other floors) kept 'changing the pull window', and every
    cycle ended in 'independent pull window changed; reobserve'. The same
    forecast that isolates every other pull (social reach, aggro reach,
    wanderers, patrol routes, floors) decides here too.
    """
    from wotlkbuddy.questing.encounter import PullPlan
    from wotlkbuddy.questing.isolation import forecast, note_positions
    if not observed or state.player.in_combat:
        return None
    note_positions(driver,observed)
    f=forecast(chosen,tuple(observed),where.position,player=state.player,driver=driver,map_id=where.map_id)
    if f.count!=1:
        return None
    log(f'Pull window: nothing near {getattr(chosen,"name",None) or chosen.entry} would join '
        f'(camp inventory of {len(observed)} seen); pulling it alone from here')
    return PullPlan(True,(chosen,),'isolated by camp inventory: 1')


def observe_isolated_pull(state,chosen,enemies,unknown,*,driver,awareness,
                          player_position,target_position,quest_entries,sleep,log):
    """Observe a single safe ranged opportunity before widening to an escort."""
    from wotlkbuddy.questing.encounter import PullPlan, pull_is_required, assess_encounter
    from wotlkbuddy.combat.crowd_control import exact_hostile
    player=state.player
    resources=state.resources
    fresh=getattr(awareness,'_fresh',None)
    if (not callable(fresh) or not pull_is_required(driver,chosen,quest_entries)
            or resources is None or player.in_combat or player.dead
            or player.health<.95*player.max_health or resources.mana<.90*resources.max_mana
            or chosen.classification!='normal' or chosen.level is None
            or not 0<chosen.level<=player.level
            or not exact_hostile(state,chosen) or unknown or len(enemies)<2):
        return state,None
    first=player_position(state)
    initially_open=isolated_window(first.position,chosen,enemies,enemies,unknown)
    if not initially_open and len(enemies)>6:
        return state,None
    denied=PullPlan(False,tuple(enemies),'independent pull window changed; reobserve')
    memory=getattr(driver,'patrol_window_memory',None)
    if not isinstance(memory,dict):
        memory={}
        driver.patrol_window_memory=memory
    current,observed,opened=observe_patrol_window(state,chosen,enemies,first,
        awareness=awareness,fresh=fresh,player_position=player_position,sleep=sleep,
        log=log,memory=memory)
    if current.player.in_combat:
        return current,None
    if not opened:
        if observed is not None and not initially_open:
            return current,None
        where=player_position(current)
        alone=alone_by_inventory(current,chosen,observed,where,driver,log)
        if alone is not None:
            return current,alone
        # Only a group seen during these observations qualifies; the snapshot
        # this call started with may already be wrong.
        group=group_instead_of_waiting(current.player,current.resources,where.position,
                                       chosen,tuple(observed or ()),quest_entries)
        if group is not None:
            log(f'Taking the group as it stands instead of waiting for a window: {group.reason}')
            return current,group
        pair=pair_after_waiting(current,chosen,observed,where,driver,memory,log)
        if pair is not None:
            return current,pair
        return current,denied
    where=player_position(current)
    from dataclasses import replace
    if (current.player.dead or current.resources is None
            or current.player.health<.95*current.player.max_health
            or current.resources.mana<.90*current.resources.max_mana):
        return current,denied
    try:
        actual=replace(chosen,position=target_position(current),health=current.combat_target.health)
    except (OSError,ValueError,RuntimeError,TimeoutError):
        return current,denied
    if actual.position.distance_to(chosen.position)>2.:
        return current,denied
    plan=assess_encounter(current.player,current.resources,where.position,actual,(actual,),quest_entries)
    if not plan.allowed:
        return current,plan
    log(f'Independent pull window: exact target {actual.entry} {actual.guid}; '
        f'{len(observed)-1} other hostiles spatially separated in two observations; reactive defense armed')
    return current,PullPlan(True,(actual,),'observed independent ranged pull window')


def guard_margins(origin,primary,enemies):
    """Signed distances outside the player detection and guard assist ranges."""
    # The low-health flee radius belongs to encounter assessment.
    # For the opener watch the immediate gap as the patrol departs.
    assist=MIN_TARGET_SEPARATION+2.
    return {m.guid:(p-max(22.,(mob_roles.detection_yards(m.entry) or 20.)+3),t-assist)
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


def rested(state):
    """Full enough to open on three: 90% health and 85% mana."""
    r=getattr(state,'resources',None)
    return bool(r is not None and r.max_mana and state.player.max_health
                and state.player.health>=.90*state.player.max_health
                and r.mana>=.85*r.max_mana)


def fair_group_now(state,chosen,observed,where,driver,log):
    """A target with fair-fight company that will not leave: take them together.

    Live 20261219-234134: Ivar the Foul (13) with Ravenclaw Slaves (11, 12)
    milling a few yards from him at level 16. They wander inside a 3-5 yard
    radius, so no window ever opens: after he had cleared the slaves outside,
    every watch ended 'patrol still overlaps' and he walked away. Up to three
    melee all three levels below is a fight he takes at once when rested;
    watching them only spends the rest he just drank for.
    """
    from wotlkbuddy.questing.encounter import PullPlan
    from wotlkbuddy.questing.isolation import WEAK_ENGAGED, fair_fight, forecast
    if not observed or state.player.in_combat or not rested(state):
        return None
    f=forecast(chosen,tuple(observed),where.position,player=state.player,driver=driver,map_id=where.map_id)
    group=(f.chosen,*f.joiners)
    if not (2<=len(group) and f.count<=WEAK_ENGAGED and fair_fight(state.player,group)):
        return None
    who=', '.join(f'{getattr(m,"name",None) or m.entry} (level {m.level})' for m in group)
    log(f'{getattr(chosen,"name",None) or chosen.entry}: the enemies beside him are all well below '
        f'his level; taking {who} together now instead of waiting, reactive control armed')
    return PullPlan(True,tuple(group),'fair group beside the target; no window to wait for')


def pair_after_waiting(state,chosen,observed,where,driver,memory,log):
    """Two ordinary enemies he has waited on twice: fight them, control armed.

    Live 20261219-192412: a Rot Hide Mystic (healer) with a Gladerunner
    wandering eight yards from her. Every watch ended 'patrol still overlaps',
    five quest attempts failed in a row and The Dead Fields was set aside,
    though the same pair had been beaten a minute earlier. Up to two normal
    enemies not above his level are a fight he takes after two waits; reactive
    control sheeps the healer when both come.
    """
    from wotlkbuddy.questing.encounter import PullPlan
    from wotlkbuddy.questing.isolation import MAX_ENGAGED, WEAK_ENGAGED, fair_fight, forecast
    if not observed or state.player.in_combat or memory is None:
        return None
    fair=fair_group_now(state,chosen,observed,where,driver,log)
    if fair is not None:
        memory.pop(f'{chosen.guid}:pair',None)
        return fair
    f=forecast(chosen,tuple(observed),where.position,player=state.player,driver=driver,map_id=where.map_id)
    group=(f.chosen,*f.joiners)
    name=getattr(chosen,'name',None) or chosen.entry
    who=', '.join(f'{getattr(m,"name",None) or m.entry} (level {m.level})' for m in group)
    key=f'{chosen.guid}:pair'
    waits=memory.get(key,0)+1
    if waits<PATROL_PATIENCE_GIVEUP:
        memory[key]=waits
        return None
    ordinary=all(getattr(m,'classification','normal') in ('normal','unknown')
                 and isinstance(m.level,int) and 0<m.level<=state.player.level for m in group)
    if not (f.count<=MAX_ENGAGED and ordinary):
        say=f'{len(group)} would come' if f.count>MAX_ENGAGED else 'one of them is stronger than him'
        log(f'Waited twice for {name}; not taking the group ({say}: {who})')
        return None
    memory.pop(key,None)
    log(f'Waited twice for {name} to stand alone; taking {who} together, reactive control armed')
    return PullPlan(True,tuple(group),'two ordinary enemies after two waits; reactive control')
