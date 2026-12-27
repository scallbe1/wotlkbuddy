"""Session-level Mage training, funding and quest hand-in verification."""
from __future__ import annotations

import time
from dataclasses import asdict, replace

from wotlkbuddy.questing.training_goals import TrainingGoal, load_goal, save_goal
from wotlkbuddy.questing.merchant import (
    estimated_vendor_copper, should_vendor_before_training, free_bag_space)
from wotlkbuddy.questing.gear import equip_mage_upgrades
from wotlkbuddy.questing.goal_commitment import remember_trip
from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
from wotlkbuddy.questing.service_travel import visit_service_npc
from wotlkbuddy.questing.npc_visit import visit_npc, NpcTargetUnavailable
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.npc_service_turnin import turnin_ready_quests_at_npc
from wotlkbuddy.questing.training import train_available_mage_spells
from wotlkbuddy.combat.mage_hotbar import reconcile_mage_hotbar, outdated_damage_ranks
from wotlkbuddy.questing.sustain import maintain_mage_supplies
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.transport_route import TransportRequired


def training_priority(args, *, cap, quest_profile, log):
    """Read the saved goal and determine whether an automatic check is due."""
    budget_state=cap()
    training_goal=load_goal(budget_state.player.guid,budget_state.player.name)
    automatic=getattr(args,'_continuous_training_check',False)
    if getattr(args,'only',None) not in ('all','train'):
        if not automatic or (training_goal is not None and not training_goal.pending
                and training_goal.level==budget_state.player.level):
            return budget_state,training_goal,False
    resale=estimated_vendor_copper(budget_state,quest_profile)
    if resale is not None:
        log(f'Verified spare vendor loot estimate: {resale}c; cash {budget_state.resources.money_copper}c')
    if training_goal is not None:
        log(training_goal.describe(budget_state.resources.money_copper,
                                   budget_state.player.level))
    training_due = (getattr(args,'_continuous_training_check',False) and
                    budget_state.player.level>=4 and
                    (training_goal is None or training_goal.due(budget_state.player.level,
                     budget_state.resources.money_copper,budget_state.resources.free_bag_slots,
                     vendor_copper=resale)))
    # Standard WotLK Mage spell ranks are learned at even levels. Do not
    # travel back solely for a fresh odd level after a completed even-level
    # inspection; retain pending purchases and explicit training requests.
    if (training_due and training_goal is not None and
            training_goal.clean_audit_holds(budget_state.player.level)):
        training_due=False
        log('Trainer already checked at previous even level; deferring automatic visit')
    if training_goal is not None and not training_due and training_goal.pending:
        log('Training priority deferred until cash/loot or level changes; continue questing')
    return budget_state, training_goal, training_due


def missed_trainer_level(level, goal):
    """The even level whose new spells were never trained, or None.

    Mage spells arrive at even levels. A trainer audit older than the latest
    even level means real spells are waiting, not an optional errand.
    """
    latest = level - level % 2
    if goal is None or goal.pending or goal.level >= latest:
        return None
    return latest


def missing_frost_requires_check(args, driver, goal):
    """A live negative spellbook probe overrides a stale empty training budget."""
    missing=getattr(driver,'missing_essential_spells',getattr(driver,'missing_frost_spells',None))
    return (getattr(args,'_continuous_training_check',False) is True
            and isinstance(missing,set) and bool(missing)
            and goal is not None and not goal.pending)


def execute_training_phase(args, *, quest_profile, profiles_root, cap, driver,
                           location, pid, nav, db, hud, set_native_status,
                           serialize_vendor_sale, report, log):
    """Fund and visit a trainer only when the existing session policy permits."""
    budget_state, training_goal, training_due = training_priority(
        args, cap=cap, quest_profile=quest_profile, log=log)
    frost_recheck=missing_frost_requires_check(args,driver,training_goal)
    rank_recheck=rank_training_due(args,budget_state,training_goal)
    missed_level=(missed_trainer_level(budget_state.player.level,training_goal)
                  if training_due else None)
    if missed_level and training_due:
        log(f'Training priority: no trainer visit since level {training_goal.level}; '
            f'level {missed_level} spells are owed, so this visit is not optional')
    if rank_recheck:
        training_due=True
        log('Training priority: outdated live damage ranks override saved trainer audit')
    if frost_recheck:
        training_due=True
        log('Training priority: live missing essential combat spells override previous empty trainer check')
    if args.only not in ('all', 'train') and not training_due:
        return
    # Live 20261212-145837: a follow-up quest at level 18 sent Tras 524y to
    # Cain Firesong, though the trainer had been checked at level 18 and
    # nothing was outstanding. Any automatic session visit honours the audit;
    # only an explicit training run (no session) always opens the trainer.
    automatic_visit=(getattr(args,'_town_start',False) is True
                     or bool(getattr(args,'_session_identity',None)))
    if (automatic_visit and training_goal is not None
            and training_goal.clean_audit_holds(budget_state.player.level)
            and not rank_recheck and not frost_recheck):
        log(f'{"Run start: e" if getattr(args,"_town_start",False) is True else "E"}very Mage spell '
            f'for level {budget_state.player.level} is already trained (trainer checked at level '
            f'{training_goal.level}); no trainer visit')
        return
    automatic=args.only=='objectives' and training_due
    memory=getattr(args,'_training_route_memory',None)
    key=(budget_state.player.guid,budget_state.player.level)
    if automatic and memory is not None and memory.get(key,0)>time.monotonic():
        log('Trainer route temporarily deferred; continuing quest objectives')
        return
    if automatic:
        from wotlkbuddy.questing.trainer_eligibility import automatic_training_candidate
        if automatic_training_candidate(args,quest_profile,profiles_root,location,db,nav,driver,training_goal,log,essential=bool(rank_recheck or frost_recheck or missed_level)) is None:
            return
    if automatic_visit and hand_in_first(
            args, quest_profile=quest_profile, profiles_root=profiles_root, location=location,
            cap=cap, driver=driver, nav=nav, db=db, goal=training_goal, log=log):
        return
    if training_due:
        log(f'Level {budget_state.player.level}: checking training priority and actual trainer spells')
    # Equip verified upgrades before converting spare loot to copper.
    if cap().gear_scan_complete:
        equip_mage_upgrades(capture=cap,driver=driver,log=log)
    state,current=location()
    hud.set(goal='Fund Mage training',action='Selling non-quest loot before trainer')
    set_native_status('vendor')
    sale=None
    if should_vendor_before_training(state,training_goal,estimated_vendor_copper(state,quest_profile),
            minimum_slots=max(3,quest_profile.min_free_bag_slots+1)):
        sale=free_bag_space(profile=quest_profile,profiles_root=profiles_root,
            pid=pid,capture=cap,driver=driver,nav=nav,spawns=db,
            min_free_slots=1,raise_cash=True,log=log)
    else:
        log('No verified training funds or bag-space shortage requiring a sale; skipping optional merchant trip')
    if sale is not None:
        serialize_vendor_sale(sale)
        log(f'Training cash raised: {sale.copper_received}c; balance {cap().resources.money_copper}c')
    state, current = location()
    if (training_due and not rank_recheck and training_goal is not None and training_goal.pending and
            state.player.level==training_goal.level and
            state.resources.money_copper<training_goal.next_cost):
        # Refresh the saved baseline after selling. No pointless
        # trainer journey when the observed next rank is unaffordable.
        deferred=replace(training_goal,cash=state.resources.money_copper,
            free_slots=state.resources.free_bag_slots,checked_at=time.time())
        save_goal(state.player.guid,state.player.name,deferred)
        report['training_checked_level']=deferred.level
        report['training_goal']=asdict(deferred)
        log(deferred.describe(state.resources.money_copper))
        log('Still cannot afford a known upgrade after vendor; questing to earn copper')
        training_due=False
    else:
        training_due=True
    if training_due:
        try:
            visit_and_train(
                quest_profile=quest_profile, profiles_root=profiles_root,
                current=current, training_goal=training_goal, cap=cap, driver=driver,
                pid=pid, nav=nav, db=db, hud=hud, set_native_status=set_native_status,
                report=report, log=log,
                on_the_way=lambda name: remember_trip(args, cap(), f'train with {name}'))
            if memory is not None and ((frost_recheck and getattr(driver,'missing_essential_spells',getattr(driver,'missing_frost_spells',None))) or (rank_recheck and outdated_damage_ranks(cap()))):
                memory[key]=time.monotonic()+300
                log('Combat spell or rank still unresolved after trainer visit; retry deferred for five minutes')
        except (EncounterRouteUnavailable,NpcTargetUnavailable,TransportRequired) as exc:
            if not automatic:
                raise
            observed=cap()
            if (observed.truncated or observed.player.guid!=budget_state.player.guid or
                    observed.player.dead or observed.player.in_combat or
                    observed.resources is None or observed.merchant_open or
                    (observed.dialog is not None and observed.dialog.kind!='none') or
                    driver.emergency_stop_requested() or not driver.wow_is_foreground()):
                raise
            if memory is not None:
                memory[key]=time.monotonic()+300
            report['training_deferred_reason']=str(exc)
            log(f'Trainer temporarily unreachable: {exc}; continuing quest objectives')



def hand_in_first(args, *, quest_profile, profiles_root, location, cap, driver, nav, db, goal, log):
    """True when a finished quest is handed in nearer than the trainer: that comes first."""
    from wotlkbuddy.questing.trainer_eligibility import widening_trainers
    _, where = location()
    _, trainers = widening_trainers(profile=quest_profile, db=db, where=where, profiles_root=profiles_root,
                                    catalog=nearby_service_npcs, state=cap(), goal=goal, driver=driver, nav=nav)
    if not trainers:
        return False
    title = nearer_hand_in(args, quest_profile, location, trainers[0].position.distance_to(where.position))
    if title is not None:
        log(f'Training at {trainers[0].name} comes after handing in {title!r}, which is nearer')
    return title is not None


def nearer_hand_in(args, profile, location, distance):
    """Title of a finished quest, not above his level, handed in nearer than `distance`.

    Live 20261222-014157: with The Hidden Niche ready 1050 yards away he
    walked 2229 yards to the Undercity for a First Aid rank, and the way back
    from there led through a Vile Fin camp that killed him twice.
    """
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals, receiver_distance
    state, current = location()
    parked = active_delivery_deferrals(args, state)
    return next((q.title for q in state.quests
                 if q.complete and q.level <= state.player.level and q.quest_id not in parked
                 and receiver_distance(profile, q.quest_id, current.position) < distance), None)


def run_training_phases(args, *, quest_profile, profiles_root, cap, driver,
                        location, pid, nav, db, hud, set_native_status,
                        serialize_vendor_sale, report, log):
    """Class training priority first, unless a nearby object objective is ready."""
    from wotlkbuddy.questing.goal_commitment import TRAINING, end_trip, errand_waits
    if (getattr(args,'_town_start',False) is not True
            and errand_waits(args,cap(),TRAINING,log)):
        end_trip(args,cap())        # a quest was taken up instead
        return
    from wotlkbuddy.questing.local_object_priority import finish_local_object_first
    if (getattr(args,'_town_start',False) is not True
            and finish_local_object_first(args,quest_profile,location,driver,pid,log)):
        return
    execute_training_phase(args, quest_profile=quest_profile,
        profiles_root=profiles_root, cap=cap, driver=driver,
        location=location, pid=pid, nav=nav, db=db, hud=hud,
        set_native_status=set_native_status,
        serialize_vendor_sale=serialize_vendor_sale, report=report, log=log)
    end_trip(args,cap())        # there, put off, or not due: anything else raised past this line
    from wotlkbuddy.questing.first_aid import first_aid_phase
    first_aid_phase(args, cap=cap, driver=driver, location=location,
        pid=pid, nav=nav, db=db, hud=hud,
        set_native_status=set_native_status, report=report, log=log,
        hand_in=lambda distance: nearer_hand_in(args, quest_profile, location, distance))
    # The hearth bind must not depend on a town service existing this
    # cycle: once First Aid is known and no ranks are outstanding, no
    # visit would ever walk past the innkeeper again.
    from wotlkbuddy.questing.hearth import ensure_hearth_bound
    ensure_hearth_bound(cap=cap, driver=driver, nav=nav, spawns=db,
                        location=location, pid=pid, log=log)


def visit_and_train(*, quest_profile, profiles_root, current, training_goal,
                    cap, driver, pid, nav, db, hud, set_native_status, report, log, on_the_way=None):
    """Visit a verified trainer, record purchases and reconcile the character."""
    # The same widening search the trip decision used: the first radius held
    # a trainer with nothing to teach, so this check refused Cain Firesong
    # right after the bot had decided to go to him.
    from wotlkbuddy.questing.trainer_eligibility import widening_trainers
    found,trainers=widening_trainers(profile=quest_profile,db=db,where=current,
        profiles_root=profiles_root,catalog=nearby_service_npcs,state=cap(),
        goal=training_goal,driver=driver,nav=nav)
    if not found:
        raise EncounterRouteUnavailable(
            'No nearby Mage TrainClass vendor found in local Horde '
            'profile XML and corroborated by CreatureSpawns.db')
    if not trainers:
        raise EncounterRouteUnavailable('No trainer he can get to offers an appropriate Mage spell rank')
    trainer = trainers[0]
    if on_the_way is not None:
        on_the_way(trainer.name)
    set_native_status('train')
    from wotlkbuddy.questing.activity_priority_hud import show_activity_priority
    show_activity_priority(driver, 'training', current.position.distance_to(trainer.position))
    hud.set(goal=f'Train Mage at {trainer.name}',
            action='Navigating to class trainer')
    log(f'Profile-selected Mage trainer: {trainer.name} '
        f'({trainer.entry}); source={trainer.source}')
    try:
        visit_service_npc(npc_name=trainer.name, npc_id=trainer.entry,
                  pid=pid, capture=cap, driver=driver, nav=nav,
                  spawns=db, visit=visit_npc,
                  destination_hint=trainer.position, log=log)
    except TransportRequired:
        # Thunder Bluff's lifts: five tries in two minutes at a trainer he
        # cannot walk to (live 20261227-013107). The next one is asked instead.
        from wotlkbuddy.questing.trainer_eligibility import remember_empty_trainer
        remember_empty_trainer(driver, cap(), trainer)
        raise
    # NPC services and quest turn-in are not mutually exclusive.
    # Complete only ready quests explicitly targeting this verified
    # NPC in the selected profile before opening class training.
    hud.set(goal=f'Turn in ready quests at {trainer.name}',
            action='Checking journal and server quest state')
    handed_in = turnin_ready_quests_at_npc(
        profile=quest_profile, npc_name=trainer.name,
        npc_id=trainer.entry, capture=cap, driver=driver, log=log)
    report['trainer_quest_turnins'] = handed_in
    if handed_in and cap().gear_scan_complete:
        upgraded = equip_mage_upgrades(
            capture=cap, driver=driver, log=log)
        if upgraded:
            report['equipped_item_ids'] = tuple(upgraded)
    hud.set(goal=f'Learn available Mage spells at {trainer.name}',
            action='Inspecting trainer services')
    budget_after=[]
    def capture_budget(s,pending):
        budget_after.append((s,pending))
    def record_budget(s,pending):
        g=TrainingGoal(s.player.level,s.resources.money_copper,
            s.resources.free_bag_slots,pending,trainer.name,trainer.entry,
            current.map_id,(trainer.position.x,trainer.position.y,trainer.position.z),time.time())
        save_goal(s.player.guid,s.player.name,g)
        report['training_goal']=asdict(g)
        log(g.describe(s.resources.money_copper))
    report['trained_spells'] = train_available_mage_spells(
        npc_name=trainer.name, npc_id=trainer.entry,
        capture=cap, driver=driver, log=log,on_budget=capture_budget)
    report['hotbar_changes']=reconcile_mage_hotbar(capture=cap,driver=driver,log=log)
    remaining_ranks=outdated_damage_ranks(cap())
    if budget_after:
        s,pending=budget_after[-1]
        bought=set(report['trained_spells'])
        merged={(n,r):c for n,r,c in pending}
        if training_goal is not None:
            for n,r,c in training_goal.pending:
                if (n+' '+r).strip() not in bought:
                    merged.setdefault((n,r),c)
        if not bought and getattr(getattr(s,'trainer_audit',None),'total',None)==0:
            from wotlkbuddy.questing.trainer_eligibility import remember_empty_trainer
            remember_empty_trainer(driver,s,trainer)
            report['training_deferred_reason']='Empty trainer list; no completed training audit'
            log('Empty trainer catalog: retaining prior training goal; trainer excluded at this level')
        elif merged or (not remaining_ranks and not getattr(driver,'missing_essential_spells',getattr(driver,'missing_frost_spells',None))):
            record_budget(s,tuple((n,r,c) for (n,r),c in merged.items()))
        else:
            log('Trainer list empty while required combat ranks remain unresolved; training budget not marked complete')
    report['training_checked_level']=cap().player.level
    accept_trainer_quests(quest_profile,trainer,cap=cap,driver=driver,db=db,log=log)
    maintain_mage_supplies(capture=cap,driver=driver,log=log)
    verify_trainer_quests(
        quest_profile=quest_profile, trainer=trainer, handed_in=handed_in,
        cap=cap, hud=hud, report=report)


def accept_trainer_quests(quest_profile,trainer,*,cap,driver,db,log):
    """Take the quests the trainer offers before walking away.

    Live 20261219-200007: Cain Firesong offered Report to Anastasia (the level
    15 Mage quest) and the bot trained and left. The same eligibility as any
    follow-up offer: profile pickups at this NPC plus realm-catalog quests he
    gives that this character may take (group quests never).
    """
    from wotlkbuddy.questing.npc_followup import accept_followup, followup_profile
    from wotlkbuddy.questing.quest_metadata import metadata_for
    try:
        state=cap()
        unlocked=followup_profile(quest_profile,metadata_for(db),state,trainer.entry,trainer.name,0)
        accept_followup(unlocked,state,trainer.entry,trainer.name,0,capture=cap,driver=driver,
                        sleep=time.sleep,now=time.monotonic,log=log)
    except (LiveControlError,ValueError) as exc:
        latest=cap()
        if latest.player.in_combat or latest.player.dead or not driver.wow_is_foreground():
            raise
        log(f'{trainer.name}: quest offers not checked after training: {exc}')


def verify_trainer_quests(*, quest_profile, trainer, handed_in, cap, hud, report):
    """Check post-training journal and server history for verified hand-ins."""
    # An independent post-training snapshot makes the quest
    # status visible even when a turn-in happened in an earlier
    # run (and must NOT be submitted again). Only quests explicitly
    # assigned to this NPC in the current profile are included.
    trainer_quest_ids = {
        step.quest_id for step in quest_profile.steps
        if step.kind == 'turnin' and step.entry == trainer.entry
        and step.npc_name in ('', trainer.name)}
    if trainer_quest_ids:
        hud.set(action='Rechecking quest journal and server history')
        post = cap()
        flags = dict(post.quest_completions)
        still_active = {q.quest_id for q in post.quests}
        confirmations = {
            str(qid): {
                'server_history_complete': flags.get(qid) is True,
                'still_in_journal': qid in still_active,
            } for qid in sorted(trainer_quest_ids)
            if qid in flags or qid in still_active or
            qid in handed_in}
        report['post_training_quest_verification'] = confirmations
        if any(not confirmations[str(qid)]['server_history_complete'] or
               confirmations[str(qid)]['still_in_journal']
               for qid in handed_in):
            raise LiveControlError(
                f'Quest hand-in contradicted by post-training '
                f'journal/history: {confirmations!r}')


def rank_training_due(args,state,goal):
    if state is None or not getattr(args,'_continuous_training_check',False):
        return False
    gaps=outdated_damage_ranks(state)
    pending=getattr(goal,'pending',())
    for name,(rank,_) in gaps.items():
        known=[cost for n,r,cost in pending if n==name and r==f'Rank {rank}']
        if not known or state.resources.money_copper>=min(known):
            return True
    return False
