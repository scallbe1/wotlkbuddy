"""Live target engagement, verified attack recovery and post-fight cleanup."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from wotlkbuddy.questing.hunt_routes import (
    recoverable_hunt_failure, remember_pack, transient_pull_interruption, EncounterRouteUnavailable)
from wotlkbuddy.live.control import LiveControlError


@dataclass
class BlockedEngagements:
    count: int = 0


def control_approach_budget(s, plan, driver):
    """A failed selection is not proof that a bounded healer pack is unbeatable."""
    p,r=s.player,s.resources
    if (plan.reason!='healer pack requires verified control' or len(plan.enemies) not in (2,3)
            or p.dead or r is None or p.health<.95*p.max_health or r.mana<.90*r.max_mana):
        return False
    from wotlkbuddy.combat.crowd_control import is_healer,sheep_pair
    from wotlkbuddy.combat.tactics import control_rules
    healers=[m for m in plan.enemies if is_healer(m)] or list((sheep_pair(p,plan.enemies) or ())[:1])
    return bool(healers and control_rules(s,driver)
        and any(a.name=='Polymorph' and a.usable and a.cooldown_ms==0
                for a in getattr(s,'action_spells',()))
        and all(m.classification in ('normal','unknown') and m.level is not None
                and 0<m.level<=p.level+1 and m.health>0 for m in plan.enemies)
        and sum(m.health for m in plan.enemies)-max(m.health for m in healers)<=2.5*p.max_health)


def retry_local_pair(s, plan, selected_guid, expected, *, routes, driver, guard,
                     reposition, world_position, clear_remaining_aggro, capture, log):
    """Spend two local firing-position attempts on a required, manageable group."""
    if (not callable(reposition) or plan is None or not 1<=len(plan.enemies)<=3
            or 'would come' in plan.reason or 'elite patrol' in plan.reason     # nearer only makes that worse
            or not (transient_pull_interruption(plan.reason) or plan.reason in (
                'prefer isolated enemy; nearby linked group',
                'healer pack requires verified control','three-enemy pack requires verified control'))):
        return s,False
    attempt=routes.local_pull_attempts.get(selected_guid,0)
    if attempt>=2 or s.player.in_combat or getattr(s,'resources',None) is None:
        return s,False
    from wotlkbuddy.questing.encounter import assess_encounter
    from wotlkbuddy.combat.crowd_control import exact_hostile
    chosen=next((m for m in plan.enemies if m.guid==selected_guid and m.entry==expected),None)
    if chosen is None:
        return s,False
    guard(s)
    _,where=world_position(s)
    budget=assess_encounter(s.player,s.resources,where.position,chosen,plan.enemies,(expected,))
    if not (budget.allowed or control_approach_budget(s,plan,driver)):
        return s,False
    routes.local_pull_attempts[selected_guid]=attempt+1
    awareness=getattr(driver,'awareness',None)
    if not exact_hostile(s,chosen) and awareness is not None:
        from wotlkbuddy.combat.crowd_control import select_exact
        s=select_exact(s,chosen,driver=driver,fresh=awareness._fresh,max_tabs=3)
        guard(s)
    if s.player.in_combat:
        return clear_remaining_aggro(s),True
    if not exact_hostile(s,chosen):
        return s,True
    log(f'Required target {selected_guid}: retaining objective; local firing approach {attempt+1}/2')
    try:
        s,_=reposition(s,selected_guid,expected,attempt,prefer_close=True)
    except LiveControlError as exc:
        if str(exc) not in ('Target changed during LOS recovery','Target lost during Detour LOS recovery'):
            raise
        s=capture()
        guard(s)
    if s.player.in_combat:
        s=clear_remaining_aggro(s)
    return s,True


def goes_elsewhere(driver,s,world_position,entry):
    """Others of its kind stand apart: on to the next one, not waiting beside this one."""
    from wotlkbuddy.questing.loners import one_at_a_time
    return one_at_a_time(driver,s,world_position(s)[1],entry)


def controlled_quest_escort(state,driver,plan,selected_guid,fresh,defend,blocked,log):
    """Clear a controlled encounter's DPS without assigning it quest credit.

    The quest target can be the sheep. Use the ordinary corridor opener
    and defense, then let the live journal select the next quest action.
    """
    from wotlkbuddy.combat.crowd_control import controlled_damage_target
    from wotlkbuddy.questing.threat_scan import execute_preemptive_pull, verified_ranged_target
    primary=controlled_damage_target(state,driver,plan,selected_guid)
    if primary is None or primary.guid==selected_guid:
        return None
    if not verified_ranged_target(state.combat_target,primary.entry):
        log('Controlled quest pair: DPS not in verified damage range; reobserve without attacking healer')
        return state
    log(f'Controlled quest pair: clear DPS {primary.guid} before quest healer; no assumed objective credit')
    return execute_preemptive_pull(state,primary.guid,primary.entry,driver=driver,
        fresh=fresh,defend=defend,finish=lambda s:defend(s) if s.player.in_combat else s,
        blocked=blocked,log=log)


def clear_named_guard(state,plan,selected_guid,*,driver,fresh,defend,blocked,log):
    """Pull the guard the camp check named, then come back to the quest target.

    Live 20261220-022244: Ivar the Foul with Ravenclaw Slaves around him. Three
    checks said take the fight; the camp check counted a fourth slave, named
    the slave to pull first ('next pull Ravenclaw Slave (2 in that fight)'),
    and then the quest pull was rejected, remembered as unwinnable, and he
    walked to The Dead Fields. Clearing the named guard is the step that makes
    the quest fight winnable; nothing is remembered as rejected.
    """
    from wotlkbuddy.questing.isolation import cannot_select, current_choice
    from wotlkbuddy.questing.threat_scan import execute_preemptive_pull, verified_ranged_target
    awareness=getattr(driver,'awareness',None)
    choice=getattr(driver,'isolation_choice',None)
    guid=current_choice(driver)
    if (plan is None or not plan.reason.startswith('isolation:') or awareness is None
            or guid is None or guid==selected_guid or state.player.in_combat):
        return None
    entry=choice[1]
    state=awareness.acquire(state,guid,entry)
    if state.player.in_combat:
        return defend(state)
    if state.player.target_guid!=guid or not verified_ranged_target(state.combat_target,entry):
        state,other=same_name_stand_in(state,entry,selected_guid,driver=driver,awareness=awareness,log=log)
        if other is None:
            state=turn_and_select(state,guid,entry,driver=driver,awareness=awareness,log=log)
            if state.player.in_combat:
                return defend(state)
            if state.player.target_guid!=guid or not verified_ranged_target(state.combat_target,entry):
                # Live 20261220-040351: not being able to click one slave says
                # nothing about the camp. The next check plans without it.
                cannot_select(driver,guid)
                driver.isolation_choice=None
                log(f'Camp guard {guid}: turned to it and still not targetable in range from here; '
                    'planning without it for a while')
                return state
        guid=other or guid
    # Live 20261221-160137: he faced the quest target, the camp check named a
    # guard off to the side, and every opener on it failed 'Target needs to
    # be in front of you'. Four rounds of that at the keep gate, and the camp
    # respawned on him. Turn to the guard first.
    face=getattr(driver,'face_combat_target',None)
    if callable(face):
        state=face(state)
        if state.player.in_combat:
            return defend(state)
        if state.player.target_guid!=guid:
            log(f'Camp guard {guid}: lost while turning to it; looking again from here')
            return state
    log(f'Clearing the camp first: pulling guard {guid} so the quest target can be fought; '
        'coming straight back to it')
    driver.isolation_choice=None
    from wotlkbuddy.live.control import TargetInterrupted
    try:
        return execute_preemptive_pull(state,guid,entry,driver=driver,fresh=fresh,defend=defend,
            finish=lambda s:defend(s) if s.player.in_combat else s,blocked=blocked,log=log)
    except TargetInterrupted as exc:
        log(f'Camp guard {guid}: {exc}; looking again')
        state=fresh(state)
        return defend(state) if state.player.in_combat else state


def turn_and_select(state,guid,entry,*,driver,awareness,log):
    """Turn to the enemy he wants, then Tab: the client offers those in front of him first."""
    from wotlkbuddy.combat.crowd_control import select_exact
    from wotlkbuddy.live.face_point import face_point
    locate,keyboard=getattr(driver,'rest_location',None),getattr(driver,'keyboard',None)
    if not callable(locate) or keyboard is None:
        return state
    try:
        state,enemies,_=awareness.survey(state,locate()[1],probe=False)
        wanted=next((m for m in enemies if m.guid==guid),None)
        if wanted is None or state.player.in_combat:
            return state
        log(f'Camp guard: turning to {wanted.name or entry} {guid} to select it')
        state=face_point(wanted.position,capture=lambda:awareness._fresh(state),keyboard=keyboard,
                         position=lambda _:locate()[1],
                         stop_requested=lambda:driver.emergency_stop_requested() or not driver.wow_is_foreground())
    except (OSError,ValueError,RuntimeError,TimeoutError) as exc:
        log(f'Camp guard: could not turn to it ({exc})')
        return awareness._fresh(state)
    return state if state.player.in_combat else select_exact(state,wanted,driver=driver,fresh=awareness._fresh)


def same_name_stand_in(state,entry,selected_guid,*,driver,awareness,log):
    """(state, guid): the same-name enemy that did get selected, if the fight check takes it."""
    from wotlkbuddy.questing.fight_verdict import decide
    from wotlkbuddy.questing.threat_scan import verified_ranged_target
    guid=state.player.target_guid
    if (not guid or guid==selected_guid or state.player.in_combat
            or not verified_ranged_target(state.combat_target,entry)):
        return state,None
    locate=getattr(driver,'rest_location',None)
    if not callable(locate):
        return state,None
    try:
        where=locate()[1]
        state,enemies,unknown=awareness.survey(state,where,probe=False)
    except Exception as exc:  # an unreadable survey is no reason to pull
        if isinstance(exc,(KeyboardInterrupt,SystemExit)):
            raise
        return state,None
    chosen=next((m for m in enemies if m.guid==guid),None)
    if chosen is None or state.player.in_combat:
        return state,None
    verdict=decide(state,chosen,enemies,where,driver,unknown=unknown,log=log)
    if verdict.kind!='take':
        return state,None
    log(f'Camp guard: the named one cannot be selected; {chosen.name or entry} {guid} '
        f'beside it is selected and the fight check takes it ({verdict.reason})')
    return state,guid


def reject_quest_pull(s,plan,selected_guid,corpse_xyz,*,routes,allowed_sources,
                      unhittable_guids,unhittable_positions,world_position,driver,now,log,fresh,
                      defend=lambda s:s):
    """Record actual encounter rejection only after local recovery is exhausted."""
    cleared=clear_named_guard(s,plan,selected_guid,driver=driver,fresh=fresh,defend=defend,
                              blocked=unhittable_guids,log=log)
    if cleared is not None:
        return cleared
    if len(allowed_sources)>1:
        unhittable_guids.add(selected_guid)
        if corpse_xyz is not None:
            unhittable_positions.append(corpse_xyz)
    else:
        from wotlkbuddy.questing.kill_order import put_off
        put_off(allowed_sources[0])     # the quest's other kills first
        routes.route_replans+=1
        _,measured=world_position(s)
        routes.staging_visited.append(measured.position)
    if plan is not None:
        remember_pack(driver,[m.position for m in plan.enemies],now())
        from wotlkbuddy.questing.rejected_encounters import remember_rejection
        remember_rejection(driver,world_position(s)[1],plan,now())
    routes.force_spawn_search=True
    log('Quest pull rejected: '+(plan.reason if plan is not None else 'no assessment')+'; selecting another quest hunting location')
    if s.player.target_guid:
        driver.chat('/cleartarget')
        s=fresh(s)
    return s


def pull_requires_rest(state,plan):
    """Resource shortages are readiness failures, never geographic obstacles."""
    if plan is None:
        return False
    if 'health or mana too low' in plan.reason:
        return True
    resources=getattr(state,'resources',None)
    return bool(plan.reason in ('prefer isolated enemy; nearby linked group',
                                'healer pack requires verified control',
                                'three-enemy pack requires verified control')
        and resources is not None and (state.player.health<.95*state.player.max_health
                                      or resources.mana<.90*resources.max_mana))


def first_aid_gate(prepare):
    from functools import wraps
    @wraps(prepare)
    def ready(s,expected,**kwargs):
        driver=kwargs.get('driver')
        from wotlkbuddy.questing.encounter_loot import quest_loot_pending
        from wotlkbuddy.combat.controlled_recovery import wait_first_aid_ready, waits_for_first_aid
        if (waits_for_first_aid(s)
                and not (driver is not None and quest_loot_pending(driver))):
            s=wait_first_aid_ready(s,fresh=kwargs['fresh'],log=kwargs['log'])
            if s.player.in_combat:
                s=kwargs['clear_remaining_aggro'](s)
            return s,expected,None,'retry'
        return prepare(s,expected,**kwargs)
    return ready


NO_NEARER = 3           # steps toward one creature that brought him no nearer to it


def gets_nearer(driver,guid,nav,where,target,blocked,log):
    """Stay with the creature he walks to; False once the way to it no longer gets shorter.

    Live 20261231-003455, the chapel at Deathknell: two Wretched Zombies, one up the stairs and one behind a
    wall. Every few steps the other one was nearer, and he turned round 13 times in two minutes.
    """
    from wotlkbuddy.navigation.proxy import near_way
    from wotlkbuddy.navigation.route_planner import length
    from wotlkbuddy.questing.combat import creature_entry_from_guid
    from wotlkbuddy.questing.isolation import remember_choice
    remember_choice(driver,SimpleNamespace(guid=guid,entry=creature_entry_from_guid(guid)))
    try:
        left=length(near_way(nav)(where.map_id,where.position,target))
    except (AttributeError,OSError,ValueError,RuntimeError,TimeoutError,TypeError):
        return True
    known=getattr(driver,'approached',None)
    if not isinstance(known,dict):
        known=driver.approached={}
    best,misses=known.get(guid,(float('inf'),0))
    known[guid]=(left,0) if left<best-1. else (best,misses+1)
    if known[guid][1]<NO_NEARER:
        return True
    del known[guid]
    driver.isolation_choice=None
    log('No nearer to that one after several tries; another one instead')
    blocked.add(guid)
    driver.chat('/cleartarget')
    return False


def advance_to_target_floor(s,where,target,*,nav,navigate,driver,world_position,
                            capture,guard,clear_remaining_aggro,fresh,log,prefix=None):
    """Make measured progress on connected geometry before combat assessment."""
    from wotlkbuddy.questing.hunt_height_staging import lower_floor_approach_prefix
    prefix=prefix or lower_floor_approach_prefix(nav,where,target)
    if prefix is None:
        log('Target on a different floor; no verified local approach, searching geometry rather than assessing a pull')
        driver.chat('/cleartarget')
        return fresh(s),'search'
    log(f'Target height {target.z-where.z:+.1f}y; connected terrain approach, '
        'advancing a short mesh prefix and clearing route guards before assessing the objective')
    previous=getattr(driver,'entrance_approach_guid',None)
    driver.entrance_approach_guid=s.player.target_guid
    try:
        out=navigate(s,prefix[-1],approach_path=prefix)
    except LiveControlError as exc:
        from wotlkbuddy.questing.elite_evacuation import EliteEvacuation
        if isinstance(exc,EliteEvacuation) or not recoverable_hunt_failure(exc):
            raise
        out=capture()
        guard(out)
        log('Connected floor approach interrupted: '+str(exc))
    finally:
        driver.entrance_approach_guid=previous
    if out.player.in_combat:
        return clear_remaining_aggro(out),'retry'
    if world_position(out)[1].position.distance_to(where.position)>2:
        return out,'retry'
    driver.chat('/cleartarget')
    return fresh(out),'search'


def in_fireball_range(s, expected, log=lambda _: None):
    """After an approach: is the target now in range?

    If it moved while he walked (Nightlash, live 20261213-204710), the hunt
    goes after it again instead of dropping back to the static spawn search.
    """
    t = s.combat_target
    if t and t.entry_id == expected and t.attackable and not t.dead and t.fireball_in_range is True:
        return True
    log(f'Target {expected} moved out of range during the approach; following it')
    return False


@first_aid_gate
def prepare_engagement(s, expected, *, routes, allowed_sources, unhittable_guids,
                       unhittable_positions, target_xyz, world_position, driver,
                       navigate, capture, guard, clear_remaining_aggro, fresh, now, log,
                       nav=None, reposition=None):
    """Return attack, retry, or search, preserving the original target and route policy."""
    from wotlkbuddy.questing.hunt_height_staging import (target_height_reachable,FLOOR_APPROACH_HEIGHT,
        floats_above,firing_spot,lower_floor_approach_prefix)
    from wotlkbuddy.questing.entrance_model import valid_firing_offer
    t = s.combat_target
    if (not routes.force_spawn_search and t and t.entry_id in allowed_sources and t.attackable
            and not t.dead and
            s.player.target_guid not in unhittable_guids):
        expected = t.entry_id
        corpse_xyz = None
        try:
            corpse_xyz = target_xyz(s)
        except (OSError, ValueError, LiveControlError) as exc:
            log(f'Observed matching target but cannot resolve target XYZ: {exc}')
        if getattr(driver,'awareness',None) is not None and corpse_xyz is not None:
            _,where=world_position(s)
            dz=corpse_xyz.z-where.z
            offered=valid_firing_offer(driver,s,where,corpse_xyz)
            floats=floats_above(s,where,corpse_xyz)
            prefix=(lower_floor_approach_prefix(nav,where,corpse_xyz,include_indirect=len(allowed_sources)==1)
                    if not s.player.in_combat and not offered and not floats else None)
            if not s.player.in_combat and not floats and (abs(dz)>FLOOR_APPROACH_HEIGHT or prefix):
                if not gets_nearer(driver,s.player.target_guid,nav,where,corpse_xyz,unhittable_guids,log):
                    return fresh(s),expected,corpse_xyz,'search'
                s,action=advance_to_target_floor(s,where,corpse_xyz,nav=nav,navigate=navigate,
                    driver=driver,world_position=world_position,capture=capture,guard=guard,
                    clear_remaining_aggro=clear_remaining_aggro,fresh=fresh,log=log,prefix=prefix)
                return s,expected,corpse_xyz,action
            if not s.player.in_combat and not offered and not floats and not target_height_reachable(nav,where,corpse_xyz):
                log(f'Target approach blocked: {s.player.target_guid}; height {dz:+.1f}y, no connected route')
                driver.chat('/cleartarget')
                return fresh(s), expected, corpse_xyz, 'search'
        if t.fireball_in_range is not True:
            if s.player.in_combat:
                raise LiveControlError('Aggro target out of Fireball range')
            if corpse_xyz is not None:
                _pid, world = world_position(s)
                staging = firing_spot(s,world,corpse_xyz,getattr(driver,'awareness',None))
                try:
                    s = navigate(s, staging)
                except LiveControlError as exc:
                    if not recoverable_hunt_failure(exc):
                        raise
                    s=capture()
                    guard(s)
                    if s.player.in_combat:
                        s=clear_remaining_aggro(s)
                    if len(allowed_sources)>1:
                        unhittable_positions.append(corpse_xyz)
                    else:
                        _,measured=world_position(s)
                        routes.staging_visited.append(measured.position)
                    routes.force_spawn_search=True
                    routes.route_replans+=1
                    log('Unsafe live-target approach; planning alternate quest hunting route: '+str(exc))
                    return s, expected, corpse_xyz, 'retry'
                if s.player.in_combat or not in_fireball_range(s, expected, log):
                    s = clear_remaining_aggro(s) if s.player.in_combat else s
                    return s, expected, corpse_xyz, 'retry'
            else:
                log('No live NPC XYZ; will use nearby profile-filtered spawn below')
        if (s.combat_target and
                s.combat_target.entry_id == expected and
                s.combat_target.attackable and not s.combat_target.dead and
                s.combat_target.fireball_in_range is True):
            assess=getattr(driver,'assess_pull',None)
            if callable(assess):
                selected_guid=s.player.target_guid
                s,plan=assess(s,allowed_sources)
                if s.player.in_combat:
                    s=clear_remaining_aggro(s)
                    return s, expected, corpse_xyz, 'retry'
                if plan is None or not plan.allowed:
                    if pull_requires_rest(s,plan):
                        return s, expected, corpse_xyz, 'rest'
                    if len(allowed_sources)==1:
                        s,retry=retry_local_pair(s,plan,selected_guid,expected,routes=routes,
                            driver=driver,guard=guard,reposition=reposition,world_position=world_position,
                            clear_remaining_aggro=clear_remaining_aggro,capture=capture,log=log)
                        if retry:
                            return s, expected, corpse_xyz, 'retry'
                    if plan is not None and not goes_elsewhere(driver,s,world_position,expected) and (
                            transient_pull_interruption(plan.reason)
                            or plan.reason=='prefer isolated enemy; nearby linked group'):
                        raise EncounterRouteUnavailable('independent pull window changed; reobserve')
                    s=reject_quest_pull(s,plan,selected_guid,corpse_xyz,routes=routes,defend=clear_remaining_aggro,
                        allowed_sources=allowed_sources,unhittable_guids=unhittable_guids,
                        unhittable_positions=unhittable_positions,world_position=world_position,
                        driver=driver,now=now,log=log,fresh=fresh)
                    return s, expected, corpse_xyz, 'retry'
                primary=controlled_quest_escort(s,driver,plan,selected_guid,fresh,clear_remaining_aggro,unhittable_guids,log)
                if primary is not None:
                    return primary, expected, corpse_xyz, 'retry'
                if (s.player.target_guid!=selected_guid or not s.combat_target or
                        s.combat_target.fireball_in_range is not True):
                    log('Target moved during encounter survey; reacquiring')
                    return s, expected, corpse_xyz, 'retry'
            if getattr(driver,'awareness',None) is not None and not s.player.in_combat:
                try:
                    latest=target_xyz(s)
                    _,where=world_position(s)
                except (OSError,ValueError,RuntimeError) as exc:
                    log(f'Target skipped: cannot verify final firing position: {exc}')
                    driver.chat('/cleartarget')
                    return fresh(s), expected, corpse_xyz, 'search'
                offered=valid_firing_offer(driver,s,where,latest)
                if offered:
                    driver.entrance_firing_offer=None
                if not offered and not floats_above(s,where,latest) and (abs(latest.z-where.position.z)>FLOOR_APPROACH_HEIGHT or not target_height_reachable(nav,where,latest)):
                    log(f'Target approach blocked before cast: height {latest.z-where.z:+.1f}y, firing floor not verified')
                    driver.chat('/cleartarget')
                    return fresh(s), expected, corpse_xyz, 'search'
            return s, expected, corpse_xyz, 'attack'
    return s, expected, None, 'search'


def loot_after_fight(s, *, driver, fresh, clear_remaining_aggro, loot,
                     dead_guid, expected, corpse_xyz, log):
    """Clear remaining combat and drain verified corpses in the original order."""
    s = fresh(s, .15)
    if s.player.in_combat:
        log('Combat persists after target death; clearing additional attackers before loot')
        s = clear_remaining_aggro(s)
    drain=getattr(driver,'drain_encounter_loot',None)
    if callable(drain):
        driver.remember_defeated(s)
        s=drain(s)
        s=fresh(s)  # use the hunt's capture view, not the global journal
    # Loot selected verified add first, while it is still targetable,
    # then try the original objective corpse and other observed dead GUIDs.
    pending = getattr(driver, 'defeated_corpses', None)
    if callable(drain):
        pass  # Unified encounter queue already processed all known kills.
    elif isinstance(pending, dict):
        selected = s.player.target_guid
        ordered = ([selected] if selected in pending and selected != dead_guid else [])
        ordered += [dead_guid]
        ordered += [g for g in pending if g not in ordered]
        for corpse_guid in ordered[:8]:
            if s.player.in_combat:
                break
            if corpse_guid == dead_guid:
                entry, name = expected, ''
            else:
                entry, name = pending[corpse_guid]
            if s.player.target_guid != corpse_guid and name:
                select = getattr(driver, 'target_objective_name', None)
                # Prefer last-target reselect; name is only a hint.
                driver.chat('/targetlasttarget')
                s = fresh(s)
                if s.player.target_guid != corpse_guid and callable(select) and select(name):
                    s = fresh(s)
            s = loot(s, corpse_xyz if corpse_guid == dead_guid else None,
                     corpse_guid, entry)
            pending.pop(corpse_guid, None)
    else:
        s = loot(s, corpse_xyz, dead_guid, expected)
    return s


def execute_engagement(s, expected, corpse_xyz, *, blocked, unhittable_guids,
                       unhittable_positions, objectives, collect_items, spec, observed,
                       qlog, attack, capture, guard, driver, fresh, clear_remaining_aggro,
                       loot, log):
    """Attack one verified target, then verify post-fight loot and quest credit."""
    from wotlkbuddy.questing.combat import UnhittableMobError, objective_progress
    from wotlkbuddy.questing.hunt_attack import TargetReassessment
    before = qlog(s)
    before_text = tuple(o.description for o in before.objectives)
    dead_guid = s.player.target_guid
    from wotlkbuddy.combat.encounter_reserve import reserve_for,record_completed
    reserve=reserve_for(driver)
    previous_count=reserve.completed
    initial=s
    try:
        s = attack(s, expected, observed.index,
                   objective_progress(observed.description))
    except TargetReassessment as exc:
        latest=capture()
        guard(latest)
        if latest.player.in_combat:
            latest=clear_remaining_aggro(latest)
            guard(latest)
        log(f'Quest target reassessment: {exc}; refreshing objective without unverified kill credit')
        return
    except UnhittableMobError as exc:
        # The cast did not damage/kill this exact GUID, and
        # bounded Detour LOS recovery failed. Exclude it from
        # both quest selection and proactive travel scanning.
        latest=capture()
        guard(latest)
        if latest.player.in_combat:
            raise LiveControlError(
                'Unhittable target entered combat; cannot '
                'safely abandon an attacker') from exc
        if latest.player.target_guid not in (
                '',exc.target_guid):
            raise LiveControlError(
                'Different mob targeted during Fireball recovery; '
                'cannot safely exclude original GUID') from exc
        blocked.count+=1
        unhittable_guids.add(exc.target_guid)
        if corpse_xyz is not None:
            unhittable_positions.append(corpse_xyz)
        log(f'Cannot hit creature {exc.target_guid}; '
            f'excluding that GUID without kill credit '
            f'({blocked.count}/3), seeking another '
            'verified quest target')
        if blocked.count>=3:
            raise LiveControlError(
                'Three verified creatures were unreachable '
                'after bounded Detour LOS recovery; wait out the '
                'wander behind cover, then re-plan from live position') from exc
        if latest.player.target_guid == exc.target_guid:
            driver.chat('/cleartarget')
            latest=fresh(latest)
        return
    s = loot_after_fight(s, driver=driver, fresh=fresh,
                         clear_remaining_aggro=clear_remaining_aggro, loot=loot,
                         dead_guid=dead_guid, expected=expected, corpse_xyz=corpse_xyz, log=log)
    if reserve.completed==previous_count:
        # Successful direct objective kill; defensive handoff already records
        # its entire linked encounter and must not be counted a second time.
        confirmed=dead_guid in getattr(driver,'finished_corpses',set())
        record_completed(driver,initial,s,(dead_guid,) if confirmed else (),log)
    objectives.after_loot(
        s, qlog=qlog, collect_items=collect_items, spec=spec,
        observed=observed, before_text=before_text, log=log)
