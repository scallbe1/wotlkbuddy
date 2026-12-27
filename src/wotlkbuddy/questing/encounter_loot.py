"""Drain the combat-log corpse queue at encounter boundaries, regardless of quest."""
from math import atan2, cos, sin, pi, inf
from time import monotonic, sleep as real_sleep
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import follow_world_path, validate_nav_path


def select_corpse(state, where, cg, entry, name, *, driver, fresh, exact, log):
    """Observe each target selection before replacing it with another command."""
    if exact(state,cg,entry) or state.player.in_combat:
        return state,where
    for command in ('/targetlastenemy','/targetlasttarget'):
        driver.chat(command)
        for _ in range(3):
            state,where=fresh(state)
            if exact(state,cg,entry) or state.player.in_combat:
                return state,where
        log(f'Corpse selection {command}: target={state.player.target_guid or "<none>"}; '
            f'dead={getattr(state.combat_target,"dead",None)}')
    if name and driver.target_objective_name(name):
        for _ in range(3):
            state,where=fresh(state)
            if exact(state,cg,entry) or state.player.in_combat:
                return state,where
        log(f'Corpse name selection: target={state.player.target_guid or "<none>"}; '
            f'dead={getattr(state.combat_target,"dead",None)}')
    return state,where


def corpse_route(nav,where,point,*,radius,exclude=(),log):
    """Try the direct stand-off, then projected positions around the corpse."""
    origin=where.position
    angle=atan2(origin.y-point.y,origin.x-point.x)
    for offset in (0.,pi/3,-pi/3,2*pi/3,-2*pi/3,pi):
        desired=Vec3(point.x+radius*cos(angle+offset),
                     point.y+radius*sin(angle+offset),point.z)
        if any(desired.distance_to(old)<.5 for old in exclude):
            continue
        try:
            # Preserve the ordinary direct path first. Alternate positions
            # use actual mesh projection when the provider supports it.
            project=getattr(nav,'nearest_point',None)
            dest=project(where.map_id,desired) if callable(project) else desired
            if (dest is None or dest.distance_to(desired)>2
                    or dest.distance_to(point)>3.5):
                continue
            raw=nav.find_path(where.map_id,origin,dest)
            if not raw or raw[0].distance_to(origin)>3 or raw[-1].distance_to(dest)>1.5:
                continue
            path=validate_nav_path(raw,origin,dest,max_distance=70,max_step=5)
            if path:
                return path,desired
        except (OSError,ValueError,RuntimeError,TimeoutError):
            continue
    log('No complete local route to a reachable corpse interaction position')
    return None,None


def approach_corpse(state, where, point, distance, *, cg, retry_after, now, nav, driver, observe, log,
                    close=False):
    """Recheck measured range after each approach; try a different angle on failure."""
    if distance<=(1.8 if close else 3.5):
        return state,where,True
    if distance>40:
        log(f'Loot deferred: {cg}; corpse {distance:.1f}y away exceeds 40y approach limit')
        return state,where,False
    if nav is None:
        log(f'Loot deferred: {cg}; no navigation available; height difference {point.z-where.z:+.1f}y')
        return state,where,False
    tried=[]
    for attempt in range(3):
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Encounter loot interrupted')
        radius=1.3 if close or attempt else 2.5
        path,dest=corpse_route(nav,where,point,radius=radius,exclude=tried,log=log)
        if path is None:
            break
        tried.append(dest)
        log(f'Loot approach: {attempt+1}/3 {cg}; {where.position.distance_to(point):.1f}y away, '
            f'height difference {point.z-where.z:+.1f}y')
        report=follow_world_path(path,sample=observe,keyboard=driver.keyboard,
            stop_requested=driver.emergency_stop_requested,expected_quest_id=None,
            expected_map_id=where.map_id,max_seconds=30,arrival_yards=1.,
            progress=log,on_threat=None,on_aggro=None,
            can_traverse=lambda a,b:nav.segment_clear(where.map_id,a,b))
        state,where=observe()
        if state.player.in_combat:
            return state,where,False
        if report.stopped_reason!='complete':
            from wotlkbuddy.questing.hunt_routes import recoverable_hunt_failure
            error=LiveControlError(report.stopped_reason)
            if not recoverable_hunt_failure(error):
                raise error
            log('Corpse route blocked; trying another measured approach: '+str(error))
        remaining=where.position.distance_to(point)
        if remaining<=(2.5 if close else 3.5):
            return state,where,True
        log(f'Corpse still {remaining:.1f}y away after approach; trying closer ground')
    retry_after[cg]=now()+8
    return state,where,False


def settled_frame(state,fresh):
    """The second new frame after a mouse move.

    Telemetry is written every 0.15 s, so the first new frame can still be
    from before the move. Judging the spot by it, the probe moved on while
    the loot cursor was showing on the corpse (The operator watched it happen; live
    20261220-122215: 85 points tried twice, the corpse never seen).
    """
    state,where=fresh(state)
    if state.player.in_combat:
        return state,where
    return fresh(state)


def hover_select_corpse(state,where,cg,entry,*,driver,fresh,exact,log):
    """Select a dead exact GUID via the world cursor; never click a name match."""
    mouse_factory=getattr(driver,'corpse_mouse',None)
    if not callable(mouse_factory) or getattr(state,'mouse_world_dead',None) is None:
        if not getattr(driver,'hover_select_unavailable_logged',False):
            driver.hover_select_unavailable_logged=True
            log('Corpse hover-select unavailable: no mouse bind or world-cursor telemetry')
        return state,where
    from wotlkbuddy.live.world_mouse import world_mouse_probe_points
    mouse=mouse_factory()
    probes=0
    other_dead=set()
    for x,y in world_mouse_probe_points():
        if corpse_seconds_left(driver,cg,entry)<=0:
            log(f'Corpse hover-select stopped for {cg}: the corpse has despawned by now '
                f'({probes} cursor point(s) tried)')
            return state,where
        probes+=1
        mouse.move(x,y)
        state,where=settled_frame(state,fresh)
        if state.player.in_combat:
            return state,where
        if state.mouse_world_guid!=cg or not state.mouse_world_dead or state.spell_targeting:
            if state.mouse_world_dead and state.mouse_world_guid:
                other_dead.add(state.mouse_world_guid)
            continue
        state,where=fresh(state)
        if state.player.in_combat:
            return state,where
        if state.mouse_world_guid!=cg or not state.mouse_world_dead or state.spell_targeting:
            continue
        mouse.left_click()
        state,where=fresh(state)
        if exact(state,cg,entry):
            log(f'Corpse selected by verified WorldFrame GUID: {cg}')
            return state,where
        if state.player.in_combat:
            return state,where
    log(f'Corpse hover-select did not hold {cg}: {probes} cursor point(s) '
        f'tried, {len(other_dead)} other dead GUID(s) seen under cursor')
    return state,where


def acquire_corpse(state,where,cg,entry,name,*,driver,fresh,exact,log):
    state,where=select_corpse(state,where,cg,entry,name,
        driver=driver,fresh=fresh,exact=exact,log=log)
    if not state.player.in_combat and not exact(state,cg,entry):
        state,where=hover_select_corpse(state,where,cg,entry,
            driver=driver,fresh=fresh,exact=exact,log=log)
    return state,where


# Looting a corpse underfoot is always fine. Walking to one is only fine when
# the character could survive a pull on the way: enough health and mana, and
# no living hostile near the path or the corpse. Otherwise recover first; the
# post-rest drain loots the corpse if it is still there.
UNDERFOOT_YARDS=8.0
LOOT_WALK_HEALTH=.50
LOOT_WALK_MANA=.30
LOOT_THREAT_CLEARANCE=25.0
QUEST_LOOT_HEALTH=.25  # a quest corpse is looted now unless he is nearly dead


def _segment_distance(point,start,end):
    """Horizontal distance from ``point`` to the segment start-end."""
    dx,dy=end.x-start.x,end.y-start.y
    span=dx*dx+dy*dy
    t=0. if span==0 else max(0.,min(1.,((point.x-start.x)*dx+(point.y-start.y)*dy)/span))
    return ((point.x-start.x-t*dx)**2+(point.y-start.y-t*dy)**2)**.5


def loot_walk_risk(state,where,point,threats):
    """Why walking from ``where`` to a corpse at ``point`` is unsafe now, or None.

    ``threats(state,center,radius)`` lists living non-passive creature
    positions; without it only the resource floor applies.
    """
    player,resources=state.player,state.resources
    if player.health<LOOT_WALK_HEALTH*max(1,player.max_health):
        return f'health {100*player.health//max(1,player.max_health)}% below {LOOT_WALK_HEALTH:.0%}'
    if (resources is not None and resources.max_mana>0
            and resources.mana<LOOT_WALK_MANA*resources.max_mana):
        return f'mana {100*resources.mana//resources.max_mana}% below {LOOT_WALK_MANA:.0%}'
    if not callable(threats):
        return None
    start=where.position
    middle=type(start)((start.x+point.x)/2,(start.y+point.y)/2,(start.z+point.z)/2)
    radius=min(80.,start.distance_to(point)/2+LOOT_THREAT_CLEARANCE)
    try:
        hostiles=threats(state,middle,radius)
    except (OSError,ValueError,RuntimeError) as exc:
        return f'threat census unavailable ({exc})'
    if not isinstance(hostiles,(tuple,list)):
        return None  # no census bound (offline doubles); the resource floor still applied
    for hostile in hostiles:
        gap=_segment_distance(hostile,start,point)
        if gap<=LOOT_THREAT_CLEARANCE and abs(hostile.z-point.z)<=10:
            return f'living hostile {gap:.0f}y from the path'
    return None


def beside_a_strong_one(state,point,threats):
    """The body lies in sight of a creature far above him: no quest item is worth that walk.

    Live 20261227-061327: he went for an Outrunner's body with Sharptalon (31) 13 yards
    from the way, and died. The kill had counted already.
    """
    from wotlkbuddy.live.world_position import observed_race_token,passive_creature
    from wotlkbuddy.questing.elite_avoidance import far_above
    from wotlkbuddy.questing.planned_route import elite_radius
    if not callable(threats):
        return False
    try:
        near=threats(state,point,45.)
    except (OSError,ValueError,RuntimeError):
        return False
    race=observed_race_token(state)
    return isinstance(near,(tuple,list)) and any(
        far_above(state.player,m) and not passive_creature(m,race_token=race)
        and m.position.distance_to(point)<=elite_radius(m.entry,None,state.player.level) for m in near)


def loot_candidates(state,where,*,driver,corpse_position,retry_after,attempted,deferred,
                    nearby_only,now,log):
    """Reachable remembered corpses, leaving unsafe walks for after recovery."""
    candidates=[]
    for cg,(entry,name) in tuple(driver.defeated_corpses.items()):
        if cg in attempted or retry_after.get(cg,0)>now():
            continue
        if corpse_seconds_left(driver,cg,entry)<=0:
            retire_corpse(driver,cg,retry_after,log,f'{name or entry} has despawned by now '
                          '(the server removes a normal corpse a minute after the kill)')
            continue
        point=observed_corpse_point(driver,state,cg,corpse_position,retry_after,now,log)
        if point is None:
            continue
        distance=where.position.distance_to(point)
        left=corpse_seconds_left(driver,cg,entry)
        if left<distance/RUN_YARDS_PER_SECOND+LOOT_SECONDS:
            retire_corpse(driver,cg,retry_after,log,f'{name or entry} {distance:.1f}y away despawns '
                          f'in {max(0.,left):.0f}s, before he could reach and loot it')
            continue
        if distance>corpse_approach_limit(driver,entry,nearby_only) or (
                nearby_only and abs(point.z-where.z)>4):
            continue
        risk=(loot_walk_risk(state,where,point,getattr(driver,'loot_threats',None))
              if distance>UNDERFOOT_YARDS else None)
        if (risk is not None and quest_corpse(driver,cg,entry)
                and state.player.health>=QUEST_LOOT_HEALTH*max(1,state.player.max_health)
                and not beside_a_strong_one(state,point,getattr(driver,'loot_threats',None))):
            # Live 20261219-051805: Captain Dargol's corpse (the quest skull)
            # was 'deferred' for a living Ancestor 19y off; he walked away to
            # rest and the corpse could have despawned. A quest kill's corpse
            # is the objective itself: loot it now, defense armed.
            if cg not in deferred:
                deferred.add(cg)
                log(f'Quest loot: {name or entry} {distance:.1f}y away; looting it now although {risk}')
            risk=None
        if risk is None:
            candidates.append((distance,cg,entry,name,point))
        elif cg not in deferred:
            deferred.add(cg)
            lasts=(f'; the corpse despawns in {left:.0f}s, likely before he is back'
                   if left<inf else '')
            log(f'Loot deferred: {name or entry} {distance:.1f}y away; {risk}; recovering first{lasts}')
    return candidates


# AzerothCore Corpse.Decay defaults: a normal creature's corpse is removed 60 s
# after the kill, a rare's or elite's after 300 s. Live 20261220-221759: five
# Dalaran Apprentice corpses went while he rested, swept the cursor 40 s for
# one of them, and walked to others ('Loot expired ... no longer present').
CORPSE_SECONDS={0:60.}
LONG_CORPSE_SECONDS=300.
RUN_YARDS_PER_SECOND=6.
LOOT_SECONDS=4.          # select the corpse and open it once there


def corpse_seconds_left(driver,cg,entry,now=None):
    """Seconds until the server removes this corpse; inf when the kill time is unknown."""
    died=(getattr(driver,'corpse_died_at',None) or {}).get(cg)
    if died is None:
        return inf
    try:
        from wotlkbuddy.navigation.crowd_model import load_crowd
        template=load_crowd()[0].get(entry)
    except (OSError,ValueError):
        template=None
    # An entry outside the open-world table (a quest's own creature) gets the
    # long timer: better one wasted walk than a quest corpse given up.
    life=CORPSE_SECONDS.get(template.rank,LONG_CORPSE_SECONDS) if template else LONG_CORPSE_SECONDS
    return died+life-(now or monotonic)()


def retire_corpse(driver,cg,retry_after,log,why):
    _,retired=corpse_bookkeeping(driver)
    driver.defeated_corpses.pop(cg,None)
    retry_after.pop(cg,None)
    retired.add(cg)
    log(f'Loot skipped: {why}')


def quest_corpse(driver,cg,entry):
    """This corpse is what a quest needs: marked at the kill, or the hunt's own source."""
    return (cg in (getattr(driver,'quest_corpses',()) or ())
            or entry in (getattr(driver,'active_quest_entries',()) or ()))


def quest_loot_pending(driver):
    """A remembered corpse of a creature a quest needs is still unlooted."""
    corpses=getattr(driver,'defeated_corpses',None)
    return isinstance(corpses,dict) and any(quest_corpse(driver,cg,entry)
                                            for cg,(entry,_) in corpses.items())


def corpse_approach_limit(driver,entry,nearby_only):
    """Keep ordinary travel loot local; quest-source loot gets priority."""
    if nearby_only:
        # 3.5y only ever looted corpses underfoot; corridor kills 4-8y away
        # are still the immediate path's own kills and worth one short walk
        # before a rest that outlives the corpse.
        return 8.0
    return 40.  # prioritize quest loot in ordering, not by discarding ordinary kills


def corpse_bookkeeping(driver):
    """Share missing-corpse observations and retired GUIDs across phases."""
    for name,factory in (('corpse_missing_since',dict),('retired_corpses',set)):
        if getattr(driver,name,None) is None:
            setattr(driver,name,factory())
    return driver.corpse_missing_since,driver.retired_corpses


def record_missing_corpse(driver,cg,retry_after,now,log):
    """A second missing observation after a short grace period retires the kill."""
    missing,retired=corpse_bookkeeping(driver)
    stamp=now()
    first=missing.setdefault(cg,stamp)
    if stamp-first>=8:
        driver.defeated_corpses.pop(cg,None)
        retry_after.pop(cg,None)
        missing.pop(cg,None)
        retired.add(cg)
        log(f'Loot expired: {cg}; corpse no longer present after repeated observations')
    else:
        retry_after[cg]=first+8


def observed_corpse_point(driver,state,cg,corpse_position,retry_after,now,log):
    try:
        point=corpse_position(state,cg)
    except (OSError,ValueError,RuntimeError) as exc:
        if 'not in WoW object manager' in str(exc):
            record_missing_corpse(driver,cg,retry_after,now,log)
        else:
            retry_after[cg]=now()+15
            log(f'Loot deferred: {cg}; corpse observation failed: {exc}')
        return None
    if point is None:
        record_missing_corpse(driver,cg,retry_after,now,log)
    else:
        missing,_=corpse_bookkeeping(driver)
        missing.pop(cg,None)
    return point


def confirm_loot_outcome(state,where,cg,entry,baseline,before,opened,*,
                         driver,fresh,exact,log,retry_after,now,nearby_only):
    """Decide a looting attempt: returns (state, where, processed|pending).

    A verified exact target inside interact range that shows no window and
    no inventory/cash/bag change across one re-interact is an empty corpse,
    not a failed open; dropless kills must not linger until despawn.
    """
    after=(state.tracked_item_count,state.resources.money_copper,
           state.resources.free_bag_slots)
    settled=not state.player.in_combat
    if settled and (not state.loot_open or state.loot_count==0) and (
            opened or before!=after):
        driver.finished_corpses.add(cg)
        driver.defeated_corpses.pop(cg,None)
        retry_after.pop(cg,None)
        corpse_bookkeeping(driver)[0].pop(cg,None)
        log(f'Encounter corpse processed: {cg}')
        return state,where,'processed'
    if not opened and before==after and settled and exact(state,cg,entry):
        # One re-interact covers an eaten keypress before retiring as empty.
        driver.interact()
        state,where=fresh(state)
        opened=state.loot_open or (
            baseline is not None and state.loot_sequence!=baseline)
        after=(state.tracked_item_count,state.resources.money_copper,
               state.resources.free_bag_slots)
        if (not opened and before==after and not state.player.in_combat
                and not state.loot_open):
            driver.finished_corpses.add(cg)
            driver.defeated_corpses.pop(cg,None)
            retry_after.pop(cg,None)
            corpse_bookkeeping(driver)[0].pop(cg,None)
            log(f'Corpse held no loot after re-interact; retiring as empty: {cg}')
            return state,where,'processed'
    retry_after[cg]=now()+8
    log(f'Loot not confirmed: {cg}; window opened={opened}, remaining slots={state.loot_count}, inventory/cash/bag change={before!=after}; corpse remains pending')
    if nearby_only:
        retry_after.pop(cg,None)
    return state,where,'pending'


def loot_encounter(*, initial, sample, driver, nav, corpse_position, log=lambda _:None,
                   sleep=real_sleep, max_corpses=12, now=monotonic, nearby_only=False):
    if getattr(driver,'looting_encounter',False):
        return initial
    driver.looting_encounter=True
    guid=initial.player.guid
    state=initial
    retry_after=getattr(driver,'corpse_retry_after',None)
    if retry_after is None:
        retry_after={}
        driver.corpse_retry_after=retry_after
    def observe():
        s,p=sample()
        if (s.truncated or s.player.dead or s.player.guid!=guid or
                driver.emergency_stop_requested() or not driver.wow_is_foreground()):
            raise LiveControlError('Encounter loot interrupted')
        driver.sync_kills(s)
        return s,p
    def fresh(before):
        for _ in range(24):
            sleep(.05)   # a frame every 0.05 s: a 0.10 s nap made each cursor spot cost 0.4 s
            s,p=observe()
            if s.sequence!=before.sequence:
                return s,p
        raise LiveControlError('Encounter loot telemetry stalled')
    def exact(s,cg,entry):
        return (not s.player.in_combat and s.player.target_guid==cg and
                s.combat_target and s.combat_target.entry_id==entry and s.combat_target.dead)
    try:
        state,where=observe()
        if state.player.in_combat:
            return state
        driver.remember_defeated(state)
        attempted=set()
        deferred=set()
        for _ in range(max_corpses):
            state,where=observe()
            if state.player.in_combat or state.resources.free_bag_slots<=0:
                if driver.defeated_corpses:
                    if state.player.in_combat:
                        log('Loot deferred: active combat')
                    else:
                        # Bag-pressure flag: post-encounter services vend
                        # at the next safe boundary instead of waiting for
                        # a phase edge that can be ten minutes away.
                        driver.loot_no_space=getattr(driver,'loot_no_space',0)+1
                        log('Loot deferred: no free bag slots')
                break
            candidates=loot_candidates(state,where,driver=driver,corpse_position=corpse_position,
                retry_after=retry_after,attempted=attempted,deferred=deferred,
                nearby_only=nearby_only,now=now,log=log)
            if not candidates:
                break
            distance,cg,entry,name,point=min(candidates,key=lambda x:(not quest_corpse(driver,x[1],x[2]),x[1]!=state.player.target_guid,x[0]))
            attempted.add(cg)
            log(f'Encounter loot: {name or entry} {cg}, {distance:.1f}y')
            # A failed attempt should not drag the character repeatedly off
            # the current quest/service route, but the retry must fit inside
            # the ~1 minute corpse lifetime; 45s guarantees Loot expired.
            retry_after[cg]=now()+10
            state,where,approached=approach_corpse(state,where,point,distance,
                cg=cg,retry_after=retry_after,now=now,nav=nav,driver=driver,observe=observe,log=log)
            if state.player.in_combat:
                break
            if not approached:
                continue
            state,where=acquire_corpse(state,where,cg,entry,name,
                driver=driver,fresh=fresh,exact=exact,log=log)
            if state.player.in_combat:
                break
            if not exact(state,cg,entry):
                retry_after[cg]=now()+8
                log('Exact corpse not selectable at loot range; retaining pending corpse')
                if nearby_only:
                    retry_after.pop(cg,None)  # allow the post-rest drain to retry
                continue
            try:
                actual=corpse_position(state,cg)
            except (OSError,ValueError,RuntimeError) as exc:
                log(f'Loot deferred: {cg}; final corpse position unavailable: {exc}')
                continue
            if actual is None or where.position.distance_to(actual)>3.5:
                log(f'Loot deferred: {cg}; final corpse position missing or outside interact range')
                continue
            baseline=state.loot_sequence
            before=(state.tracked_item_count,state.resources.money_copper,state.resources.free_bag_slots)
            driver.interact()
            state,where=fresh(state)
            for _ in range(4):
                if state.player.in_combat or state.loot_open or (
                    baseline is not None and state.loot_sequence!=baseline):
                    break
                state,where=fresh(state)
            if state.player.in_combat:
                break
            opened=state.loot_open or (baseline is not None and state.loot_sequence!=baseline)
            if state.loot_open:
                for _ in range(16):
                    if not state.loot_open or not state.loot_count:
                        break
                    old_count=state.loot_count
                    driver.chat(f'/run LootSlot({min(16,old_count)})')
                    state,where=fresh(state)
                    if state.player.in_combat or (state.loot_open and (state.loot_count is None or state.loot_count>=old_count)):
                        break
            state,where,_=confirm_loot_outcome(state,where,cg,entry,
                baseline,before,opened,retry_after=retry_after,now=now,
                driver=driver,fresh=fresh,exact=exact,log=log,
                nearby_only=nearby_only)
        return state
    finally:
        driver.looting_encounter=False
