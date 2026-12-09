"""Bounded live observation of independent ranged pull opportunities.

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


def observe_patrol_window(state,chosen,enemies,first,*,awareness,fresh,player_position,sleep,log):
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
        if ({e.guid for e in observed}!=old.keys()
                or any(unwinnable_enemy(state.player,e) for e in observed)):
            return state,None,False
        if isolated_window(where.position,chosen,previous,observed,unknown):
            return state,observed,True
        primary=next(e for e in observed if e.guid==chosen.guid)
        if primary.position.distance_to(chosen.position)>2:
            return state,None,False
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
    return state,None,False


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
    current,observed,opened=observe_patrol_window(state,chosen,enemies,first,
        awareness=awareness,fresh=fresh,player_position=player_position,sleep=sleep,log=log)
    if current.player.in_combat:
        return current,None
    if not opened:
        return current,None if observed is not None and not initially_open else denied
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
