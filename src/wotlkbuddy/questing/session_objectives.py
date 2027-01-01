"""Select and execute a profile-verified active quest objective."""
from __future__ import annotations

from math import isfinite

from wotlkbuddy.questing.active_objectives import (
    next_active_kill_quest, next_active_collect_quest)
from wotlkbuddy.questing.objective_diagnostics import unresolved_profile_objectives, report_active_journal
from wotlkbuddy.questing.gameobject_quests import (
    next_active_gameobject_quest, execute_gameobject_quest)
from wotlkbuddy.questing.combat import hunt_kill_objectives
from wotlkbuddy.questing.object_prerequisites import collect_prerequisite_item, prerequisite_for
from wotlkbuddy.questing.return_turnin import return_and_turnin
from wotlkbuddy.questing.quest_batching import deliver_with_deferral
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.quest_strikes import strikes_for


def prefer_lower_first(args,state,rank,rank_override):
    """Work the quest a hand-in was held back for, ahead of everything else."""
    wanted=getattr(args,'_lower_first',None)
    if rank_override is not None or rank is None or not wanted:
        return rank
    if all(q.quest_id!=wanted or q.complete for q in state.quests):
        args._lower_first=None
        return rank
    return lambda candidate:(candidate.quest_id!=wanted,*rank(candidate))


def select_objective(args, quest_profile, state, current, *, rank_override=None, decision_log=None):
    """Rank every eligible objective by observed quest level, progress and proximity."""
    from wotlkbuddy.questing import timed_quests
    from wotlkbuddy.questing.group_quests import solo_profile
    from wotlkbuddy.questing.quest_priority import quest_ranker, rank_with_deferrals
    quest_profile=solo_profile(quest_profile,getattr(getattr(state,'player',None),'level',None))
    rank=rank_override or rank_with_deferrals(quest_ranker(quest_profile,state,current),state,
                             getattr(args,'_quest_deferrals',None))
    from wotlkbuddy.questing.death_hazards import objective_risky
    memory=getattr(args,'_death_hazards',None)
    if memory is not None and rank is not None:
        base_rank=rank
        rank=lambda candidate:(objective_risky(memory,quest_profile,state,current,candidate),*base_rank(candidate))
    rank=timed_quests.first(args,state,prefer_lower_first(args,state,rank,rank_override))
    trace = None
    if decision_log is not None and rank is not None:
        from wotlkbuddy.questing.quest_decision_trace import QuestDecisionTrace
        trace = QuestDecisionTrace(rank,local_batch=rank_override is not None,
                                   hazard=memory is not None,
                                   lower_first=rank_override is None and bool(getattr(args,'_lower_first',None)))
        rank = trace
    priority={'rank':rank} if rank is not None else {}
    kill = (next_active_kill_quest(
        quest_profile, state, map_id=current.map_id, **priority)
        if args.only not in ('collect','objects') else None)
    collection = (next_active_collect_quest(
        quest_profile, state, map_id=current.map_id, **priority)
        if args.only != 'objects' else None)
    gameobject = next_active_gameobject_quest(
        quest_profile, state, map_id=current.map_id, **priority,
        **({'collect_only':True} if rank is not None and args.only=='collect' else {}))
    if args.only == 'collect' and gameobject is not None and (
            gameobject.objective_type != 'CollectItem'):
        gameobject = None
    # GameObject-backed CollectItem from the same profile step
    # supersedes an empty Mob source list; it is not an unknown
    # creature to hunt. The XML order is the final deterministic tie-break.
    options = [
        (entry.profile_step, mode, entry)
        for mode, entry in (
            ('kill', kill),
            ('collect', collection),
            ('gameobject', gameobject))
        if entry is not None]
    options.sort(key=lambda val:(
        rank(val[2]) if rank is not None else (val[0],),
        0 if val[1]=='gameobject' else 1))
    if options and options[0][1]=='gameobject' and (
            getattr(kill,'quest_id',None)==getattr(options[0][2],'quest_id',0)):
        # Those he has to kill for the same quest stand around what he picks up.
        options.sort(key=lambda val:val[1]!='kill')
    target_mode = options[0][1] if options else None
    target_quest = options[0][2] if options else None
    if target_quest is not None and objective_risky(memory,quest_profile,state,current,target_quest):
        if trace is not None:
            trace.emit(quest_profile,state,current,None,decision_log)
        return None,None,None,None
    if trace is not None:
        trace.emit(quest_profile,state,current,target_quest,decision_log)
    return target_mode, target_quest, kill, collection


def wait_for_deferred_objective(args,state,target,report,log,*,profile=None,current=None,
                                location=None,driver=None,sleep=None,cap=None,pid=None,spawns=None):
    if not getattr(args,'_session_identity',None) or target is None:
        return False
    from wotlkbuddy.questing.quest_priority import active_deferrals
    memory=getattr(args,'_quest_deferrals',None)
    expires=active_deferrals(state,memory).get(target.quest_id)
    if expires is None:
        return False
    report['active_objective']={'status':'temporarily_deferred','quest_id':target.quest_id}
    log(f'Quest {target.quest_id}: he cannot do this one yet; doing other work until that changes')
    if location is not None and driver is not None and cap is not None:
        from wotlkbuddy.questing.clear_nearby import clear_nearby
        kills=clear_nearby(location=location,cap=cap,driver=driver,log=log)
        if kills:
            report['clear_nearby']={'kills':kills}
        elif spawns is not None and leave_for_the_inn(*location(),driver=driver,capture=cap,pid=pid,spawns=spawns,log=log):
            pass            # there, the trainer, the merchants and other quests are his other work
        elif isfinite(expires):
            # Live 20261224-174931: with no other work he stood among the
            # farmhands for minutes on end, 'he cannot do this one yet'.
            memory.pop((state.player.guid,target.quest_id),None)
            report.pop('active_objective')
            log(f'Quest {target.quest_id}: nothing else to do here; back to it now')
            return False
    return True


def capture_or_scout(args,profile,*,db,location,**kw):
    """Something to capture, a place to look at, an item to use or someone to talk to. True when he went to it.

    A lift on the way is ridden. Live 20261229-122628: Dorn stands below Freewind Post, and he
    was refused the way down again and again.
    """
    from wotlkbuddy.questing.capture_session import maybe_run_capture
    from wotlkbuddy.questing.scout_quests import maybe_run_scout
    from wotlkbuddy.questing.use_quests import maybe_run_errand
    from wotlkbuddy.questing.elevator_exit import ride_out_transport
    with ride_out_transport(location=location,**{k:kw[k] for k in ('cap','driver','nav','pid','report','log')}):
        return (maybe_run_capture(args,db=db,**kw) or maybe_run_scout(args,profile=profile,db=db,**kw)
                or maybe_run_errand(args,profile=profile,db=db,**kw))
    return True             # he rode it; the next cycle goes on from there


def leave_for_the_inn(state,where,*,driver,capture,pid,spawns,log):
    """Nothing here he can do: back to town by the stone, or a teleport.

    Live 20261227-002339: he slid into a hollow among the satyrs that the navmesh
    has no way out of, and tried the same quest from it 9 times in seven minutes.
    """
    from wotlkbuddy.questing.stuck_exit import start_over_from_the_inn
    from wotlkbuddy.questing.teleport import leave_stuck_place
    if state.player.dead or state.player.in_combat:
        return False
    from wotlkbuddy.live.world_position import verified_live_position
    io=dict(driver=driver,capture=capture,position=lambda s:verified_live_position(s,pid=pid),log=log)
    return (start_over_from_the_inn(state,where,None,spawns=spawns,**io)
            or leave_stuck_place(state,where,**io) is not None)


def defer_unsupported_collection(args,state,collection,log):
    from wotlkbuddy.questing.quest_priority import remember_quest_deferral
    from wotlkbuddy.live.control import TaskInterrupted
    remember_quest_deferral(state,collection.quest_id,getattr(args,'_quest_deferrals',None),
                           TaskInterrupted('Verified item source unavailable'),log=log,unworkable=True)


def execute_active_objective(args, *, quest_profile, location, cap, driver,
                             pid, nav, db, hud, set_native_status,
                             ensure_reward_bag_space, report, log):
    """Execute one eligible objective or record why it cannot be executed."""
    state, current = location()
    from wotlkbuddy.questing.quest_priority import refresh_live_deferrals
    from wotlkbuddy.questing.journal_deferrals import audit_deferrals
    audit_deferrals(args,state,report,log)
    refresh_live_deferrals(state,current,driver,getattr(args,'_quest_deferrals',None),log)
    from wotlkbuddy.questing.escort_session import maybe_run_escort
    if maybe_run_escort(args,profile=quest_profile,state=state,current=current,location=location,
                        cap=cap,driver=driver,nav=nav,db=db,pid=pid,report=report,log=log):
        return
    from wotlkbuddy.questing.summon_session import maybe_run_summon
    if maybe_run_summon(args,profile=quest_profile,state=state,current=current,location=location,
                        cap=cap,driver=driver,nav=nav,db=db,pid=pid,report=report,log=log):
        return
    if capture_or_scout(args,quest_profile,state=state,current=current,cap=cap,driver=driver,nav=nav,
                        db=db,pid=pid,report=report,log=log,location=location):
        return
    from wotlkbuddy.questing.quest_batching import local_batch_plan, ready_receivers
    driver.ready_receivers = ready_receivers(args, quest_profile, state)
    target_mode, target_quest, kill, collection = (local_batch_plan(
        args,quest_profile,state,current,decision_log=log)
        or select_objective(args, quest_profile, state, current, decision_log=log))
    collecting = target_mode == 'collect'
    if wait_for_deferred_objective(args,state,target_quest,report,log,
            profile=quest_profile,current=current,location=location,driver=driver,cap=cap,pid=pid,spawns=db):
        return
    report_active_journal(quest_profile,state,target_quest,report,log,db=db,current=current)
    if target_quest is not None:
        from wotlkbuddy.questing.quest_priority import describe_priority
        from wotlkbuddy.questing.goal_commitment import remember_goal
        remember_goal(args,state,target_quest.quest_id,'objective',log)
        log(describe_priority(quest_profile,state,current,target_quest))
        from wotlkbuddy.questing.quest_priority import active_deferrals
        deferred=active_deferrals(state,getattr(args,'_quest_deferrals',None))
        if deferred:
            log(f'Quest priority: temporarily deprioritized quest IDs {sorted(deferred)}; '
                + ('retrying blocked quest because no unblocked eligible objective ranks ahead'
                   if target_quest.quest_id in deferred else 'choosing unblocked objective'))
    if target_quest is not None and args.only in ('all','objectives'):
        from wotlkbuddy.questing.level_milestones import next_milestone, quest_needs_milestone
        from wotlkbuddy.questing.milestone_grind import run_milestone
        milestone=(next_milestone(quest_profile,state,map_id=current.map_id,
                                 before_step=target_quest.profile_step)
                   if quest_needs_milestone(state, target_quest) else None)
        if milestone is not None:
            report['level_milestone']=run_milestone(
                milestone,location=location,cap=cap,driver=driver,pid=pid,nav=nav,
                hud=hud,set_native_status=set_native_status,log=log)
            if report['level_milestone']['status'] == 'progress':
                return
            # A no-XP pull is no success: refresh, and take the ordinary quest path.
            log('Optional level milestone made no XP progress; continuing eligible quest work')
            state, current = location()
            target_mode, target_quest, kill, collection = select_objective(
                args, quest_profile, state, current, decision_log=log)
            collecting = target_mode == 'collect'
    if collecting and not collection.sources:
        from wotlkbuddy.questing.quest_vendor import thread_vendor, execute_thread_purchase
        vendor=thread_vendor(quest_profile,collection)
        if vendor is not None:
            report['quest_vendor_purchase']=execute_thread_purchase(
                vendor,pid=pid,cap=cap,driver=driver,nav=nav,db=db,hud=hud,
                set_native_status=set_native_status,log=log,quest_id=collection.quest_id,item_id=collection.item_id,title=getattr(target_quest,'title','quest item'))
            return
    if target_quest is None:
        active_unfinished = [
            {'quest_id': q.quest_id, 'title': q.title}
            for q in state.quests if not q.complete]
        unresolved = unresolved_profile_objectives(
            quest_profile, state, map_id=current.map_id)
        report['active_objective'] = {
            'status': ('unresolved_active_objectives'
                       if unresolved else 'no_supported_objective'),
            'unfinished_quests': active_unfinished,
            'unresolved_profile_objectives': list(unresolved)}
        if unresolved:
            for issue in unresolved:
                log(f"Blocked active quest {issue['quest_id']} "
                    f"{issue['title']!r}: {issue['reason']}; "
                    f"XML={issue['xml_objectives']}; "
                    f"journal={issue['journal_objectives']}; "
                    f"QuestOrder={issue['profile_steps']}")
            log('Active profile quest not selectable; not visiting '
                'later quest givers or guessing mob targets')
        else:
            log('No eligible CollectItem/KillMob/UseObject objective '
                'in live journal and loaded profile XML')
    elif collecting and not collection.sources:
        defer_unsupported_collection(args,state,collection,log)
        report['active_objective'] = {
            'status': 'missing_item_mob_sources',
            'quest_id': collection.quest_id,
            'title': collection.title,
            'item_id': collection.item_id,
            'required_count': collection.required_count,
            'source_profile': quest_profile.source_path,
            'explanation': (
                'This CollectItem objective lacks explicit Mob '
                'source IDs in installed profile XML; cannot safely '
                'choose enemies from an item ID alone')}
        log(f'Cannot collect item {collection.item_id} for quest '
            f'{collection.quest_id}: source XML does not identify '
            'creatures that drop it. No combat started.')
    else:
        from wotlkbuddy.questing.quest_priority import defer_blocked_quest
        from wotlkbuddy.questing.bag_pressure import recover_hunt_bag_space
        from wotlkbuddy.questing.elevator_exit import ride_out_transport
        with strikes_for(state,target_quest.quest_id,getattr(args,'_quest_deferrals',None),capture=cap,log=log), recover_hunt_bag_space(ensure_space=ensure_reward_bag_space, cap=cap, report=report, log=log), ride_out_transport(location=location, cap=cap, driver=driver, nav=nav, pid=pid, report=report, log=log), defer_blocked_quest(
                state,target_quest.quest_id,getattr(args,'_quest_deferrals',None),log=log,capture=cap):
            complete_objective(
                args, quest_profile=quest_profile, target_mode=target_mode,
                target_quest=target_quest, kill=kill, collection=collection,
                cap=cap, driver=driver, pid=pid, nav=nav, db=db, hud=hud,
                set_native_status=set_native_status,
                ensure_reward_bag_space=ensure_reward_bag_space, report=report, log=log,
                location=location)


def complete_objective(args, *, quest_profile, target_mode, target_quest, kill,
                       collection, cap, driver, pid, nav, db, hud,
                       set_native_status, ensure_reward_bag_space, report, log, location=None):
    """Complete the selected quest and verify its reward before returning."""
    collecting = target_mode == 'collect'
    quest_title = target_quest.title
    hud.set(goal=f'Complete active quest: {quest_title}',
            action='Selecting profile-verified objective enemy')
    set_native_status('hunt', target_quest.quest_id)
    from wotlkbuddy.questing.activity_priority_hud import show_objective_priority
    show_objective_priority(driver, quest_profile, target_quest, location)
    if target_mode=='gameobject':
        pass
    elif collecting:
        log(f'CollectItem from profile: {quest_title!r} '
            f'(quest {collection.quest_id}), '
            f'item={collection.item_id} x'
            f'{collection.required_count}, '
            f'Mob IDs={collection.sources}'
            f'{" (verified loot catalog)" if collection.sources_from_catalog else ""}; '
            f'journal={collection.journal_description!r}')
    elif target_mode=='kill':
        log(f'Active objective from profile: {quest_title!r} '
            f'(quest {kill.quest_id}), '
            f'KillMob entry {kill.mob_entry}, '
            f'journal={kill.objective_description!r}')
    if target_mode=='gameobject':
        log(f'GameObject quest from {"verified loot catalog" if target_quest.source_from_catalog else "profile XML"}: '
            f'{target_quest.title!r}, quest={target_quest.quest_id}, '
            f'entry={target_quest.object_id} '
            f'({target_quest.object_name}), '
            f'type={target_quest.objective_type}')
        hud.set(action=f'Finding verified {target_quest.object_name}')
        needed=prerequisite_for(target_quest.quest_id,target_quest.object_id)
        if needed is not None:
            prereq=collect_prerequisite_item(
                needed, profile=quest_profile, pid=pid,
                capture=cap, driver=driver, nav=nav,
                spawns=db, log=log)
            if prereq is not None:
                report['prerequisite_hunt'] = prereq.to_dict()
            ensure_reward_bag_space()
        hunt = execute_gameobject_quest(
            goal=target_quest, pid=pid, capture=cap,
            driver=driver, nav=nav,
            max_seconds=args.max_seconds, log=log)
    else:
        hunt = hunt_kill_objectives(
            profile=quest_profile, quest_id=target_quest.quest_id,
            pid=pid, capture=cap, driver=driver, nav=nav,
            spawns=db, max_seconds=args.max_seconds,
            max_kills=(args.collect_max_kills if collecting
                       else args.max_kills),
            collect_items=collecting, log=log)
    report['active_objective'] = hunt.to_dict()
    if not hunt.objectives_complete:
        raise LiveControlError(
            f'Quest {target_quest.quest_id} objectives not '
            f'complete: {hunt.status}; no turn-in attempted')
    # An executor can finish its own stage without completing the real quest.
    latest=cap()
    pending=next((q for q in latest.quests if q.quest_id==target_quest.quest_id),None)
    if pending is not None and not pending.complete:
        report['objective_stage_complete']={'quest_id':target_quest.quest_id,'mode':target_mode}
        log(f'Quest {target_quest.quest_id}: stage complete; refreshing journal before next objective')
        return
    from wotlkbuddy.questing.quest_batching import postpone_completed_objective
    if location is not None and postpone_completed_objective(args,quest_profile,location,
            target_quest.quest_id,report,log):
        return
    hud.set(goal=f'Turn in quest: {quest_title}',
            action='Checking bag space before reward')
    ensure_reward_bag_space()
    hud.set(goal=f'Turn in quest: {quest_title}',
            action='Returning to profile turn-in NPC')
    set_native_status('turnin', target_quest.quest_id)
    completed = deliver_with_deferral(args,return_and_turnin,
        profile=quest_profile, quest_id=target_quest.quest_id,
        pid=pid, capture=cap, driver=driver, nav=nav, spawns=db,
        max_seconds=450, log=log)
    report['quest_turnin'] = completed.to_dict()
    if completed.status not in ('turned_in', 'already_turned_in'):
        raise LiveControlError(
            f'Quest {target_quest.quest_id} hand-in failed: '
            f'{completed.status}: {completed.explanation}')
    from wotlkbuddy.questing.gear_review import review_reward
    review_reward(quest_title, capture=cap, driver=driver, log=log, hud=hud, report=report)
