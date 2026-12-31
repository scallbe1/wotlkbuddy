"""Opportunistic collection of nearby profile-backed quest offers."""
from math import inf
from time import monotonic
from wotlkbuddy.questing.activity_priority_hud import show_activity_priority
from wotlkbuddy.questing.npc_catalog import nearby_profile_quest_givers, profile_object_givers
from wotlkbuddy.questing.escort_session import visit_rested as visit_npc     # rests first beside an escort
from wotlkbuddy.questing import leveling_plan
from wotlkbuddy.questing.quest_priority import YARDS_PER_LEVEL
from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.quest_offers import accept_npc_offers
from wotlkbuddy.questing.missed_quests import offer_retry_due, CATCHUP_RADIUS
from wotlkbuddy.questing.givers_on_the_way import asked
from wotlkbuddy.questing.quest_travel import DISCOVERY_RADIUS, plan_recovery_offer, visit_remote_quest_giver


def remembered_checks(memo,profile,state,db,current,stamp):
    """Bring back who had nothing for him, and do not stop a trip for those either."""
    from wotlkbuddy.questing.offer_memory import offer_context,restore_offer_checks
    context=offer_context(profile,state,db,current.map_id) if memo is not None else None
    restore_offer_checks(memo,context,state.player,stamp)
    for key in tuple(memo or ()):
        if isinstance(key,tuple) and key[0]=='no_offer':
            asked(state,db,current,key[-1])
    return context


def offer_already_open(profile,state,giver):
    """The state, when this giver's quest offer is already on screen.

    Live 20261213-221914: the Corpse Laden Boat's next quest was open 2 yards
    away; the visit closed it first and clicking the boat again opened
    nothing. A detail panel the profile has this giver offer is accepted
    where it stands.
    """
    from wotlkbuddy.questing.quest_offers import matching_direct_offer
    if getattr(state,'dialog',None) is None or state.dialog.kind not in ('detail','reward'):
        return None
    if state.dialog.kind == 'reward' and getattr(giver,'role','quest') == 'object':
        return None
    return state if matching_direct_offer(profile,state,giver.entry,giver.name,panel=state.dialog.kind) else None


def accept_giver(giver,visited,*,profile,cap,driver,slots,recovery,log,allowed=None):
    """One shared acceptance path; a giver whose offer cannot be taken is deferred, not the end of the cycle."""
    is_object=getattr(giver,'role','quest')=='object'
    detail=getattr(visited,'dialog',None)
    try:
        return accept_npc_offers(npc_name=giver.name,npc_id=giver.entry,
            capture=cap,driver=driver,max_quests=min(4,slots),profile=profile,log=log,
            accept_existing_detail=bool(detail and detail.kind in ('detail','reward')),
            **({'object_giver':True} if is_object else {}),
            **({'allowed_quest_ids':allowed} if allowed is not None else
               {'allowed_quest_ids':recovery.quest_ids} if recovery and not is_object else {}))
    except LiveControlError as exc:
        if is_object:
            log(f'{giver.name}: object giver stopped: {exc}; deferring')
            return ()
        after=cap()
        if (after.truncated or after.player.dead or after.player.in_combat or driver.emergency_stop_requested()
                or not driver.wow_is_foreground()):
            raise
        from wotlkbuddy.questing.dialog_cleanup import dismiss_quest_dialog
        dismiss_quest_dialog(capture=cap,driver=driver,expected_guid=after.player.guid,log=log)
        log(f'{giver.name}: offer not taken: {exc}; going on with his other quests')
        return ()


def hand_in_here(giver,visited,*,profile,cap,driver,log):
    """What this giver takes back comes before what it offers; the fresh state when he handed something in.

    Live 20261226-231857: Senani Thunderheart takes The Ashenvale Hunt (235) and
    offers another quest of that name (6383). He opened the offer, could not tell
    the two apart and gave up eight times, the finished one still in his journal.
    """
    finished={q.quest_id for q in getattr(visited,'quests',()) if q.complete}
    if getattr(giver,'role','quest')=='object' or not any(
            s.kind=='turnin' and s.entry==giver.entry and s.quest_id in finished
            for s in getattr(profile,'steps',())):
        return visited
    from wotlkbuddy.questing.dialog_cleanup import dismiss_quest_dialog
    from wotlkbuddy.questing.npc_service_turnin import turnin_ready_quests_at_npc
    # A panel left open may belong to the other quest of that name.
    dismiss_quest_dialog(capture=cap,driver=driver,expected_guid=visited.player.guid,log=log)
    try:
        turnin_ready_quests_at_npc(profile=profile,npc_name=giver.name,npc_id=giver.entry,
                                   capture=cap,driver=driver,log=log)
    except LiveControlError as exc:
        after=cap()
        if (after.player.dead or after.player.in_combat or driver.emergency_stop_requested()
                or not driver.wow_is_foreground()):
            raise
        log(f'{giver.name}: hand-in put off: {exc}')
    return cap()


def worth_the_walk(candidates,state,radius,profile,committed=False):
    """Catch-up offers within the sweep, or beyond it for a quest below everything
    in his journal (lowest level first): Escorting Erland (11), 1000 yards off,
    was never fetched while he did quests of 15 to 22 (live 20261221-010933).
    committed: he is in the middle of a quest. Live 20261229-221338 he had fought his way to Ordanus,
    sold his bags empty, and set off for a quest 3400 yards away in another zone."""
    if committed:
        return tuple(c for c in candidates if c.giver.distance<=radius)
    # Unfinished quests only: a finished one is a hand-in, not work (Sample for
    # Helbrim, 15, done with its receiver in the Barrens, held back Until Death
    # Do Us Part, 15). And only what he can work on: The Warsong Reports (19) has no known
    # way to do it, and held back Free From the Hold (20) beside a hand-in of 21
    # that took him across the continent (live 20261228-061551).
    # With a hand-in ready the candidates are all below that one already (recovery_offers).
    workable=None if profile is None else {s.quest_id for s in profile.steps if s.kind=='objective'}
    ready=any(getattr(q,'complete',False) for q in state.quests)
    lowest=min((q.level for q in state.quests if (getattr(q,'level',0) or 0)>0 and not getattr(q,'complete',False)
                and (workable is None or q.quest_id in workable)),default=inf if ready else 0)
    return tuple(c for c in candidates if c.giver.distance<=radius 
                 or (lowest and c.level_rank<lowest and c.giver.distance<=YARDS_PER_LEVEL*(lowest-c.level_rank)))


def here_now(giver,state,where,driver,db,local):
    """One who walks about is met when he comes by, not waited for, while there is a quest to work on."""
    from wotlkbuddy.questing.givers_on_the_way import met_now
    return (not local or not state.quests
            or met_now(giver.entry,state,where,driver=driver,spawns=db,at=giver.position) is not None)


def collect_profile_offers(*, profile, location, cap, driver, nav, db, pid,
                           hud, set_native_status, log, memory=None, now=monotonic,
                           recovery_memory=None,on_accepted=None,waiting=(),committed=False):
    """Local sweeps complement, rather than replace, ordinary quest discovery."""
    local=memory is not None
    state,current=location()
    if local and len(state.quests)>=23:
        log('Local quest sweep: reserving journal space')
        return {}
    from wotlkbuddy.questing.offer_memory import offer_context,save_offer_check
    memo=memory if local else recovery_memory
    remembered_checks(memo,profile,state,db,current,now())
    givers=nearby_profile_quest_givers(profile=profile,telemetry=state,
        spawns=db,origin=current.position,map_id=current.map_id,note=log)
    objects=list(profile_object_givers(profile=profile,telemetry=state,
        origin=current.position,map_id=current.map_id,spawns=db))
    near_objects=[g for g in objects if g.distance<=160 and
        (not local or offer_retry_due(memory,state.player,g.entry,now()))]
    for giver in objects:
        if giver.distance>160:
            log(f'Object quest giver {giver.name} ({giver.entry}) is '
                f'{giver.distance:.0f}y away; outside sweep distance this cycle')
        elif local and not any(g.entry==giver.entry for g in near_objects):
            log(f'Object quest giver {giver.name}: on visit cooldown; retrying later')
    if local:
        givers=sorted(givers,key=lambda g:g.distance)
    if memo is not None:
        givers=[g for g in givers if offer_retry_due(memo,state.player,g.entry,now()) and here_now(g,state,current,driver,db,local)]
        near_objects=[g for g in near_objects if offer_retry_due(memo,state.player,g.entry,now())]
    recovery=None
    from wotlkbuddy.questing.missed_quests import recovery_offers
    if local and not givers and not near_objects:
        radius = 160 if state.quests else DISCOVERY_RADIUS
        candidates=worth_the_walk(recovery_offers(profile,state,current,db,memory,now=now(),
                                                  radius=DISCOVERY_RADIUS,waiting=waiting),state,radius,profile,committed)
        recovery=plan_recovery_offer(candidates,location=location,driver=driver,nav=nav,
                                     state=state,world=current,now=now,log=log)
    elif not local and not givers and not near_objects and recovery_memory is not None:
        # In ordinary quest runs nobody is at the feet to visit, and walking
        # to the next unaccepted profile giver is exactly catch-up's job.
        candidates=recovery_offers(profile,state,current,db,recovery_memory,now=now(),waiting=waiting,
                                   radius=inf if leveling_plan.active() else DISCOVERY_RADIUS)  # its next zone
        recovery=plan_recovery_offer(candidates,location=location,driver=driver,
                                     nav=nav,state=state,world=current,now=now,
                                     log=log) if candidates else None
    if recovery:
        givers=[recovery.giver]
        log(f'Quest catch-up: checking unresolved quests {sorted(recovery.quest_ids)} '
            f'at {recovery.giver.name}, {recovery.giver.distance:.0f}y away')
    if near_objects and not recovery:
        log('Object quest givers in range: '
            + ', '.join(f'{g.name} ({g.distance:.0f}y)' for g in near_objects))
        givers=(sorted(list(givers)+near_objects,key=lambda g:g.distance)
                if local else list(givers)+near_objects)
    log(f'{"Local quest sweep" if local else "Unresolved, reachable profile quest givers"}: {len(givers)} eligible givers')
    accepted={}
    if not givers:
        return accepted
    set_native_status('quests')
    for giver in givers[:4 if local else 12]:
        before,where=location()
        if local and (len(before.quests)>=23 or
                where.position.distance_to(giver.position)>(DISCOVERY_RADIUS if recovery else 160)):
            continue
        from wotlkbuddy.questing.realm_profile import eligible_giver_ids
        allowed=eligible_giver_ids(profile,before,db,giver,where.map_id)
        if allowed is not None and not allowed:
            continue
        hud.set(goal=f'Accept quests from {giver.name}',action='Navigating to quest giver')
        show_activity_priority(driver, 'pickup', where.position.distance_to(giver.position))
        log(f'Quest decision: pickup from {giver.name} ({giver.entry}), '
            f'{where.position.distance_to(giver.position):.1f}y away; '
            f'{"ranked reachable catch-up" if recovery else "eligible profile-backed sweep"} '
            f'from {giver.source}')
        log(f'Profile quest giver: {giver.name} ({giver.entry}) from {giver.source}')
        driver.last_offer_panel_checked=False
        try:
            open_offer=offer_already_open(profile,cap(),giver)
            if open_offer is not None:
                visited=open_offer
            elif recovery:
                visited=visit_remote_quest_giver(giver,location=location,driver=driver,nav=nav,
                    visit=visit_npc,now=now,pid=pid,capture=cap,spawns=db,log=log,
                    object_giver=(getattr(giver,'role','quest')=='object'))
            else:
                visited=visit_npc(npc_name=giver.name,npc_id=giver.entry,pid=pid,capture=cap,
                driver=driver,nav=nav,spawns=db,radius=CATCHUP_RADIUS if recovery else 240,
                destination_hint=giver.position,log=log,
                object_giver=(getattr(giver,'role','quest')=='object'))
        except (NpcTargetUnavailable,EncounterRouteUnavailable,LiveControlError) as exc:
            # An unreachable giver defers to a later cycle in every mode;
            # only a genuinely unsafe player state may stop the run.
            after=cap()
            if (after.truncated or after.player.guid!=before.player.guid or
                    after.player.dead or after.player.in_combat or
                    after.merchant_open or (after.dialog and after.dialog.kind!='none') or
                    driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                raise LiveControlError('Unsafe state after quest giver visit') from exc
            log(f'Quest sweep: {giver.name} unavailable: {exc}; deferring this giver')
        else:
            visited=hand_in_here(giver,visited,profile=profile,cap=cap,driver=driver,log=log)
            slots=max(0,23-len(cap().quests)) if local else 4
            if slots:
                accepted[giver.name]=accept_giver(giver,visited,profile=profile,
                    cap=cap,driver=driver,slots=slots,recovery=recovery,log=log,allowed=allowed)
                if on_accepted is not None and accepted[giver.name]:
                    on_accepted(accepted[giver.name])
        asked(before,db,where,giver.entry)
        if memo is not None:
            key=(before.player.guid,before.player.level,giver.entry)
            memo[key]=now()
            if giver.name in accepted and not accepted[giver.name]:
                if getattr(driver,'last_offer_panel_checked',False) is True:
                    memo[('no_offer',*key)]=now()
                    save_offer_check(offer_context(profile,before,db,where.map_id),giver.entry)
                    log(f'{giver.name}: verified no matching offer; remembered for 30 minutes across restarts or until quest state changes')
                else:
                    # No dialogue is not evidence that the NPC has no offers.
                    log(f'{giver.name}: no acceptance confirmed; short visit cooldown only')
    return accepted

def escort_follower(args,**kwargs):
    """Follow an escort NPC the moment an ordinary pickup accepts his quest."""
    if kwargs.get('db') is None:
        return None
    def follow(quest_ids):
        from wotlkbuddy.questing.escort_session import follow_accepted_escort
        if follow_accepted_escort(args,quest_ids,**kwargs):
            # Live 20261228-161552: 'Freedom to Ruul' is handed in at Splintertree, close by. This cycle
            # read the quests before he took it, so he left for Stonetalon and came back for it.
            from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
            raise HuntSliceExpired(kwargs['cap']().player.guid,next(iter(quest_ids)),'the escort is over; looking at his quests again')
    return follow


def run_offer_phase(args, *, profile, location, cap, driver, nav, db, pid,
                    hud, set_native_status, report, log, profiles_root=None):
    memory=getattr(args,'_local_offer_memory',None)
    local=args.only=='objectives'
    recovery_memory=None
    if not local and args.only in ('all','quests') and db is not None:
        # Persistent per-process memory so continuous runs can walk to
        # distant unaccepted givers (catch-up) without retry ping-pong.
        recovery_memory=memory if memory is not None else getattr(args,'_recovery_offer_memory',None)
        if recovery_memory is None:
            recovery_memory=args._recovery_offer_memory={}
    if args.only not in ('all','quests') and not (local and memory is not None):
        return
    from wotlkbuddy.questing.goal_commitment import current_goal, errand_waits
    if not local and profiles_root is not None:
        from wotlkbuddy.questing.crossing import release_goal
        release_goal(args,profile,cap())
    if not local and errand_waits(args,cap(),'Walking to other quest givers',log):
        # Live 20261219-234134 and the next run: he cleared the guards in
        # front of Ivar the Foul's house, a pull was refused, and this
        # catch-up walked him 227 yards to Deathstalker Erland. A committed
        # quest is only given up by quest strikes (set aside after five
        # failed tries), never by an errand.
        report['accepted_quests']={}
        return
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
    offers=collect_profile_offers(profile=profile,location=location,cap=cap,
        driver=driver,nav=nav,db=db,pid=pid,hud=hud,
        set_native_status=set_native_status,log=log,memory=memory if local else None,
        recovery_memory=recovery_memory,waiting=active_delivery_deferrals(args,cap()),
        committed=current_goal(args,cap()) is not None,
        on_accepted=escort_follower(args,profile=profile,location=location,cap=cap,driver=driver,
                                    nav=nav,db=db,pid=pid,report=report,log=log))
    report['local_accepted_quests' if local else 'accepted_quests']=offers
    if local and db is not None:
        from wotlkbuddy.questing.hearth import move_hearth_to_quests
        move_hearth_to_quests(profile=profile,cap=cap,driver=driver,nav=nav,spawns=db,
                              location=location,pid=pid,log=log)
    from wotlkbuddy.questing.flightpath_discovery import load_flight_memo
    if db is not None:      # every trip from here on may fly, the one to the zeppelin too
        load_flight_memo(args,cap(),driver=driver,db=db,log=log)
    if local and not errand_waits(args,cap(),'Flight path discovery',log):
        from wotlkbuddy.questing.flightpath_discovery import (discover_local_flightpath,
            discover_zone_flightpath)
        discover_local_flightpath(args,location=location,cap=cap,driver=driver,
            nav=nav,db=db,pid=pid,log=log)
        # Then, if a node in this zone is still unknown, go and get it rather
        # than waiting for questing to wander past it.
        from wotlkbuddy.questing.quest_batching import nearest_objective
        discover_zone_flightpath(args,location=location,cap=cap,driver=driver,
            nav=nav,db=db,pid=pid,log=log,
            work_yards=lambda state,where: nearest_objective(args,profile,state,where)[1])
    if (args.only!='quests' or memory is None or any(offers.values())):
        return
    if profiles_root is not None:
        from wotlkbuddy.questing.crossing import change_continent
        from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
        from wotlkbuddy.questing.quest_priority import active_deferrals
        state=cap()
        # What failed again and again here does not keep him on this continent.
        aside=(*active_delivery_deferrals(args,state),*active_deferrals(state,getattr(args,'_quest_deferrals',None)))
        if change_continent(profile=profile,profiles_root=profiles_root,location=location,cap=cap,
                            driver=driver,nav=nav,db=db,pid=pid,report=report,log=log,waiting=aside):
            return
    # After the ordinary offer search finds nothing, and no journal work
    # remains, allow a single bounded native XP milestone attempt.
    state,current=location()
    if state.quests:
        return
    from wotlkbuddy.questing.level_milestones import next_milestone
    from wotlkbuddy.questing.milestone_grind import run_milestone
    goal=next_milestone(profile,state,map_id=current.map_id)
    if goal:
        report['level_milestone']=run_milestone(
            goal,location=location,cap=cap,driver=driver,pid=pid,nav=nav,
            hud=hud,set_native_status=set_native_status,log=log)
