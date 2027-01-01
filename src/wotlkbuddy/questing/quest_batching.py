from copy import copy
"""Conservative geographic batching of independently eligible active quests."""
from math import inf
from time import monotonic
from wotlkbuddy.questing.merchant import next_ready_profile_turnin
from wotlkbuddy.questing import trips
from wotlkbuddy.questing.quest_priority import YARDS_PER_LEVEL, active_deferrals, effort, quest_ranker

SHORT_PAUSE=30.


def receiver_distance(profile,quest_id,origin):
    steps=[s for s in profile.steps if s.kind=='turnin' and s.supported
           and s.quest_id==quest_id and s.entry>0 and s.npc_name]
    if len(steps)!=1 or steps[0].world_position is None:
        return inf
    return trips.yards(origin,steps[0].world_position)


def receiver_position(profile,quest_id):
    steps=[s for s in profile.steps if s.kind=='turnin' and s.supported
           and s.quest_id==quest_id and s.entry>0 and s.npc_name]
    return steps[0].world_position if len(steps)==1 else None


ROAD_STEP=15.


RECEIVER_CAMP_YARDS=40.


def safe_road(state,current,destination):
    """True when the way to a receiver crosses only country he outlevels.

    The operator (20261219): lower-level hand-ins first because they lead back
    to zones he has been through -- but a completed quest can hand in at
    Tarren Mill, and that walk once left the road into creatures he could not
    beat. Every hostile spawn whose aggro range the straight line passes
    through (realm creature templates, faction-checked; elites are the elite
    planner's) must be no more than one level above him, and no camp on it
    beyond his budget. A line, not the walked path, so it is a test of the
    country; where he would fly, only the walks to and from the flight.
    """
    from wotlkbuddy.navigation.crowd_model import Crowd
    from wotlkbuddy.live.world_position import observed_race_token
    from wotlkbuddy.game.types import Vec3
    if destination is None or current is None:
        return False
    b=destination
    def line(a,b):
        steps=max(1,int(a.distance_to(b)//ROAD_STEP))
        return [Vec3(a.x+(b.x-a.x)*i/steps,a.y+(b.y-a.y)*i/steps,a.z+(b.z-a.z)*i/steps) for i in range(steps+1)]
    from math import hypot
    def at_receiver(spawn):
        return hypot(spawn[1]-b.x,spawn[2]-b.y)<=RECEIVER_CAMP_YARDS
    try:
        crowd=Crowd(current.map_id,state.player.level,observed_race_token(state))
        fights=[s for leg in trips.way(current.position,b)[1] for s in crowd.fights(line(*leg))]
        # The receiver's own camp is the destination, cleared one pull at a
        # time on arrival like any objective camp; only its level counts.
        # Live 20261220-213718: three level 14 Dalaran Apprentices standing
        # at the Dalaran Crate made the road 'unsafe' for a level 17, and
        # Border Crossings was never handed in.
        # Live 20261221: the Dusty Shelf (The Hidden Niche) is upstairs from
        # Snarlmane (23); he never sees the shelf unless you walk into his
        # room. A creature at the receiver on another floor is not the road.
        from wotlkbuddy.questing.isolation import apart
        fights=[s for s in fights if not (at_receiver(s) and apart(Vec3(*s[1:4]),b))]
        return not any(crowd.templates[s[0]].maxlevel>state.player.level+1
                       or (crowd.unwinnable(s) and not at_receiver(s)) for s in fights)
    except (OSError,ValueError,KeyError):
        return False


def nearest_ready(profile,state,current,*,excluded=()):
    """The ready hand-in to make first.

    Of those with a safe road the one that makes the way round all of them shortest,
    flights and the Hearthstone counted in; one a level lower may make it
    YARDS_PER_LEVEL longer (the operator, 20261219: lower-level hand-ins lead back
    to zones he has been through; 20270101: no very long walks). A hand-in whose road
    crosses stronger country ranks after those, nearest first.
    Unknown receiver locations preserve legacy XML precedence instead of
    assuming the NPC is distant or safe to skip.
    """
    player=state.player.level
    levels={q.quest_id:(q.level if q.level>0 else player) for q in state.quests}
    def rank(q):
        distance=receiver_distance(profile,q.quest_id,current.position)
        if distance==inf:
            return (0,0,-1.)
        if safe_road(state,current,receiver_position(profile,q.quest_id)):
            return (1,levels.get(q.quest_id,player),distance)
        return (2,0,distance)
    found={}
    def noted(q):
        found[q.quest_id]=(q,rank(q))
        return found[q.quest_id][1]
    first=next_ready_profile_turnin(profile,state,excluded=excluded,rank=noted)
    if first is None:
        return None
    if found[first.quest_id][1][0]==1:
        safe={i:(receiver_position(profile,i),key[1]) for i,(_,key) in found.items() if key[0]==1}
        return found[trips.first_stop(current.position,safe,YARDS_PER_LEVEL)][0]
    # One close by before a journey: live 20261228-055726 he finished the spiders 700 yards from
    # Ziz Fizziks (21), crossed the continent for Mebok (20), and would have had to come back.
    journey=receiver_distance(profile,first.quest_id,current.position)
    far=tuple(q.quest_id for q in state.quests if not
              receiver_distance(profile,q.quest_id,current.position)<=journey/CLOSE_BY)
    close=next_ready_profile_turnin(profile,state,excluded=(*excluded,*far),rank=rank) if journey<inf else None
    if close is None or close.quest_id==first.quest_id or rank(close)[0]!=rank(first)[0]:
        return first
    return close


def beside_him(profile,lower,below,current,state):
    """His next work is right here and the lower hand-in a journey: the work first, not there and back.

    Live 20261228-221810: at Bael Modan, with the next step of Revenge of Gann there, he left
    for Freewind Post.
    """
    journey=receiver_distance(profile,below.quest_id,current.position)
    if getattr(lower,'profile_step',None) is None:
        return False
    return journey<inf and objective_distance(profile,lower,current,state)<=journey/CLOSE_BY


CLOSE_BY=4.             # a hand-in this many times nearer than the journey he is about to make


def vendor_objective_distance(profile,candidate,origin):
    """Distance to the merchant that sells a CollectItem objective, or None.

    Live 20261218-041916: The Chill of Death needs a Coarse Thread bought
    from Abigail Shiel in Brill. That objective has no hotspots, so its
    location read as unknown and the quest ranked behind everything else
    for the whole run, standing 50 yards from the vendor.
    """
    steps=getattr(profile,'steps',())
    index=getattr(candidate,'profile_step',0)
    step=steps[index-1] if 0<index<=len(steps) else None
    if (origin is None or step is None or getattr(step,'kind',None)!='objective'
            or getattr(step,'objective_type',None)!='CollectItem'):
        return None
    spec=next((o for q in getattr(profile,'quests',()) if q.quest_id==candidate.quest_id
               for o in q.objectives if o.kind=='CollectItem' and o.entry==step.entry),None)
    sellers={s.entry for s in getattr(spec,'sources',()) if s.kind=='vendor'}
    places=[v.world_position for v in getattr(profile,'vendors',())
            if v.entry in sellers and v.world_position is not None]
    if not places:
        return None
    return min(trips.yards(origin,p) for p in places)


def objective_distance(profile,candidate,current,state):
    """Estimate locality, never bind an item to a journal row by position.

    A multi-item collection selector may return a provisional first item until
    the executor resolves GetItemInfo names. In that case consider other
    source-backed items with an unfinished matching count as possible goals.
    Actual item selection and combat remain subject to the existing name checks.
    """
    step=profile.steps[candidate.profile_step-1]
    definition=next((q for q in profile.quests if q.quest_id==candidate.quest_id),None)
    if definition is None:
        return inf
    if hasattr(candidate,'sources') and not candidate.sources:
        bought=vendor_objective_distance(profile,candidate,getattr(current,'position',None))
        return inf if bought is None else bought
    entries={step.entry}
    if hasattr(candidate,'sources') and step.objective_type=='CollectItem':
        from wotlkbuddy.questing.combat import objective_progress
        quest=next(q for q in state.quests if q.quest_id==candidate.quest_id)
        pending=[q for q in quest.objectives if not q.done and q.kind.lower()=='item']
        counts={p[1] for q in pending if (p:=objective_progress(q.description)) is not None}
        # A positively name-bound selected item has a known destination.
        tracked_id=getattr(state,'tracked_item_id',None)
        tracked_name=getattr(state,'tracked_item_name',None)
        selected_bound=(tracked_id==step.entry and tracked_name and any(
            q.description.rpartition(':')[0].strip().casefold()==tracked_name.strip().casefold()
            for q in pending))
        if not selected_bound:
            for spec in definition.objectives:
                if (spec.kind!='CollectItem' or spec.count not in counts
                        or not any(src.kind=='mob' for src in spec.sources)):
                    continue
                if spec.entry==tracked_id and tracked_name and not any(
                        q.description.rpartition(':')[0].strip().casefold()==tracked_name.strip().casefold()
                        for q in pending):
                    continue
                entries.add(spec.entry)
    from wotlkbuddy.questing.hunt_objective_state import COMPLETED_COLLECT_ITEMS
    if step.objective_type=='CollectItem':
        unfinished={e for e in entries if (candidate.quest_id,e) not in COMPLETED_COLLECT_ITEMS}
        if not unfinished:
            unfinished={spec.entry for spec in definition.objectives
                        if spec.kind=='CollectItem'
                        and (candidate.quest_id,spec.entry) not in COMPLETED_COLLECT_ITEMS}
        entries=unfinished or entries
    points=[p for spec in definition.objectives
            if spec.kind==step.objective_type and spec.entry in entries
            for p in spec.hotspots]
    return min((trips.yards(current.position,p) for p in points),default=inf)


def nearest_objective(args,profile,state,current):
    """(the nearest unfinished quest objective he can work on, yards to it); (None, inf) without one."""
    from wotlkbuddy.questing.session_objectives import select_objective
    plain=copy(args)
    plain._death_hazards=None
    yards=lambda c:objective_distance(profile,c,current,state)
    candidate=select_objective(plain,profile,state,current,rank_override=lambda c:(yards(c),))[1]
    return (None,inf) if candidate is None else (candidate,yards(candidate))


def batching_allowed(args,state):
    return (getattr(args,'_continuous_training_check',False)
            and args.only=='objectives' and len(state.quests)<23
            and state.resources is not None and state.resources.free_bag_slots>2)


def local_batch_plan(args,profile,state,current,*,ready=None,decision_log=None):
    """Select a nearby actionable objective before a known remote receiver."""
    if not batching_allowed(args,state):
        return None
    ready=ready or nearest_ready(profile,state,current)
    if ready is None:
        return None
    distance=receiver_distance(profile,ready.quest_id,current.position)
    if distance==inf:
        return None
    from wotlkbuddy.questing.session_objectives import select_objective
    base=quest_ranker(profile,state,current)
    deferred=active_deferrals(state,getattr(args,'_quest_deferrals',None))
    levels={q.quest_id:q.level for q in state.quests}
    # Doing the objective first walks here -> objective -> receiver; doing it
    # later walks here -> receiver -> objective. The leg between them is the
    # same either way, so the objective goes first exactly when it is nearer
    # than the receiver.
    local_radius = distance
    def local(candidate):
        # A few-second 'reobserve' pause at the objective is not a reason to
        # walk 900y to a receiver. Live: Grimson the Pale's cave, deferred
        # 15s while a guard moved, was left for Ivar's turn-in.
        level=levels.get(candidate.quest_id,0)
        return (deferred.get(candidate.quest_id,0)-monotonic()<=SHORT_PAUSE
                and 0<level<=state.player.level
                and objective_distance(profile,candidate,current,state)<inf
                and (objective_distance(profile,candidate,current,state)<local_radius
                     # ...but higher-level work not yet started does not
                     # hold up a lower-level hand-in (the operator, 20261219:
                     # lower-level quests first; their receivers are in zones
                     # safe for him). Work already under way is finished.
                     and (level<=levels.get(ready.quest_id,level) or started(candidate)
                          or not safe_road(state,current,receiver_position(profile,ready.quest_id)))
                     # Lowest-level quests first: a lower quest's work comes
                     # before a higher quest's hand-in wherever either is
                     # (live 20261213: level 20 'Journey to Hillsbrad
                     # Foothills' took a level 19 Tras to Hillsbrad while
                     # level 14-18 Silverpine quests waited in his log).
                     or distance>NEXT_DOOR_YARDS and level<levels.get(ready.quest_id,0)
                     and effort(objective_distance(profile,candidate,current,state),level)
                         <effort(distance,levels[ready.quest_id])))
    def started(candidate):
        from wotlkbuddy.questing.quest_priority import quest_progress
        quest=next((q for q in state.quests if q.quest_id==candidate.quest_id),None)
        return quest is not None and quest_progress(quest)>0
    def rank(candidate):
        return (not local(candidate),*base(candidate))
    messages=[]
    diagnostics={'decision_log':messages.append} if decision_log is not None else {}
    plan=select_objective(args,profile,state,current,rank_override=rank,**diagnostics)
    candidate=plan[1]
    if candidate is None or not local(candidate):
        return None
    if decision_log is not None:
        decision_log(f'Quest decision: local objective before completed quest {ready.quest_id} '
                     f'receiver {distance:.1f}y away')
        for message in messages:
            decision_log(message)
    return plan


def resume_ready_delivery(args,profile,state,*,log):
    """Retain a progressing receiver across cycle boundaries, not across owners."""
    memory=getattr(args,'_delivery_resume',None)
    if not isinstance(memory,dict):
        return None
    owner=state.player.guid
    qid=memory.get(owner)
    if qid is None:
        return None
    if qid in active_delivery_deferrals(args,state):
        memory.pop(owner,None)
        return None
    quest=next_ready_profile_turnin(profile,state,
        excluded=tuple(q.quest_id for q in state.quests if q.quest_id!=qid))
    if quest is None:
        memory.pop(owner,None)
        return None
    log(f'Quest {qid}: resuming progressing delivery to original receiver before other quest work')
    return quest


def why_not_workable(profile,state,quest,current,deferred):
    """Plain reason a journal quest is not being worked, for the log."""
    from wotlkbuddy.questing.profile import condition_value
    from wotlkbuddy.questing.quest_metadata import character_tokens
    from wotlkbuddy.questing.combat import next_collect_objective
    from wotlkbuddy.live.control import LiveControlError
    if quest.quest_id in deferred:
        return 'set aside: he cannot win its fight yet or it has no known source'
    steps=[s for s in profile.steps if s.quest_id==quest.quest_id and s.kind=='objective']
    if not steps:
        return 'no objective steps in the loaded profiles'
    if not any(s.supported for s in steps):
        return 'its objective type is not supported yet'
    race,cls=character_tokens(state)
    journal={q.quest_id for q in state.quests}
    done={qid for qid,ok in getattr(state,'quest_completions',()) if ok}
    for step in steps:
        bad=[c for c in step.conditions if condition_value(c,level=state.player.level,race=race,
             class_name=cls,map_id=current.map_id,active_quests=journal,completed_quests=done) is not True]
        if bad:
            return f'profile condition not met: {bad[0]}'
        if step.objective_type=='CollectItem':
            try:
                next_collect_objective(profile,state,quest.quest_id)
            except LiveControlError as exc:
                spec=next((q for q in profile.quests if q.quest_id==quest.quest_id),None)
                live='; '.join(f'{o.kind} {o.description!r}' for o in quest.objectives) or 'none'
                xml='; '.join(f'{o.kind} {o.entry} x{o.count}' for o in spec.objectives) if spec else 'none'
                return f'journal and profile disagree: {exc} (journal: {live}; profile: {xml})'
    return 'no reachable objective location'


def explain_lower_quests(args,profile,state,current,ready,log):
    """Log why each lower-level journal quest is not being done before the hand-in."""
    from wotlkbuddy.questing.quest_priority import active_deferrals
    deferred=active_deferrals(state,getattr(args,'_quest_deferrals',None))
    ceiling=next((q.level for q in state.quests if q.quest_id==ready.quest_id),0)
    if ceiling>=state.player.level:
        ceiling=inf  # a higher-level region waits for everything here
    seen=getattr(args,'_lower_quest_notes',None)
    if not isinstance(seen,dict):
        seen={}
        args._lower_quest_notes=seen
    from wotlkbuddy.questing.delivery_readiness import can_visit_receiver
    for quest in state.quests:
        if (quest.complete or quest.quest_id==ready.quest_id or not 0<(quest.level or 0)<ceiling
                or can_visit_receiver(profile,quest)):  # delivery-only: a hand-in, not work
            continue
        note=(f'Lowest level first: {quest.title!r} (level {quest.level}) is not being done before '
              f'{ready.title!r}: {why_not_workable(profile,state,quest,current,deferred)}')
        if seen.get(quest.quest_id)!=note:
            seen[quest.quest_id]=note
            log(note)


def lower_level_work(args,profile,state,current,ready,*,db=None):
    """A journal quest below the hand-in's level that he can work on now, or None.

    The operator: lowest-level quests first, wherever they are. Live
    20261213: with Proving Allegiance (12), The Dead Fields (14) and
    Investigate the Alchemist Shop (16) in his log, level 19 Tras set off
    for Tarren Mill to hand in Journey to Hillsbrad Foothills (20).
    """
    player=state.player.level
    # A scaling quest (level -1) counts as his own level.
    levels={q.quest_id:(q.level if q.level>0 else player) for q in state.quests}
    ceiling=levels.get(ready.quest_id,0)
    if ceiling<=0:
        return None
    # A hand-in above his level, farther off than other work, belongs to
    # the next, harder region: that nearer work comes first whatever its
    # level (the operator: Beren's Peril, level 21, before Hillsbrad's level
    # 20 hand-in at 19; 'travel to higher-level regions is low priority').
    # One at his own level is not: live 20261221-010933, level 17, he left
    # Resting in Pieces and Rot Hide Origins (17, both done) for Beren's
    # Peril (21) and A Husband's Revenge (20); the operator: hand those in first.
    journey=receiver_distance(profile,ready.quest_id,current.position)
    region=journey if ceiling>player else -1.
    def qualifies(c):
        level=levels.get(c.quest_id,0)
        away=objective_distance(profile,c,current,state)
        return level>0 and (level<ceiling and effort(away,level)<effort(journey,ceiling) or away<region)
    from wotlkbuddy.questing.quest_priority import active_deferrals
    deferred=active_deferrals(state,getattr(args,'_quest_deferrals',None))
    from wotlkbuddy.questing.session_objectives import select_objective
    base=quest_ranker(profile,state,current)
    # Death-site backoff must not reorder this.
    plain=copy(args)
    plain._death_hazards=None
    # Walk down the list: the first choice may not qualify (above the
    # hand-in's level, set aside, no location) while a lower one further
    # down does. Live 20261213-165915: only the top choice was checked, so
    # The Dead Fields (14) never got a look and he swam toward Tarren Mill.
    rejected=set()
    while True:
        lowest=lambda c:(c.quest_id in rejected,c.quest_id in deferred,*base(c))
        candidate=select_objective(plain,profile,state,current,rank_override=lowest)[1]
        if candidate is None or candidate.quest_id in rejected:
            break
        if (candidate.quest_id not in deferred and candidate.quest_id!=ready.quest_id
                and qualifies(candidate)
                and objective_distance(profile,candidate,current,state)<inf):
            return candidate
        rejected.add(candidate.quest_id)
    if db is not None:
        from wotlkbuddy.questing.quest_metadata import metadata_for
        from wotlkbuddy.questing.summon_quests import pending_summon
        memory=getattr(args,'_summon_memory',None)
        plan=pending_summon(state,current,metadata_for(db),memory if isinstance(memory,dict) else {},
                            deferred=deferred)
        if plan is not None and 0<plan.level and (plan.level<ceiling or region>0):
            return plan
        from wotlkbuddy.questing.capture_session import plan_capture
        plan=plan_capture(args,state,current,db)
        if plan is not None and 0<plan.level and (plan.level<ceiling or region>0):
            return plan
    return None


def ready_below(profile,state,current,below,*,excluded=()):
    """The lowest ready hand-in under level `below` with a known receiver.

    Live 20261221-153252: The Hidden Niche (18) was ready 180 yards away, but
    Journey to Hillsbrad (20) ranked first, so 'lowest level first' compared
    Beren's Peril (21) against that and sent him 1100 yards off. Lowest level
    first counts hand-ins too: one at or below his level and below the work
    picked goes first.
    """
    player=state.player.level
    levels={q.quest_id:(q.level if q.level>0 else player) for q in state.quests}
    # A hand-in above his own level still waits (the next region's errand).
    low=tuple(q.quest_id for q in state.quests if levels[q.quest_id]>=min(below,player+1))
    def rank(q):
        distance=receiver_distance(profile,q.quest_id,current.position)
        return (distance==inf,levels[q.quest_id],distance)
    found=next_ready_profile_turnin(profile,state,excluded=(*excluded,*low),rank=rank)
    if found is None or receiver_distance(profile,found.quest_id,current.position)==inf:
        return None
    return found


# He is in the same town: handing in costs a minute, coming back for it costs a journey.
NEXT_DOOR_YARDS=150.


def next_door(args,profile,state,current,*,excluded=()):
    """A finished quest whose receiver is next door, unless work is nearer still.

    Live 20261224-214306: Souvenirs of Death (25) was done and its receiver 65
    yards away, and he left Tarren Mill for The Rescue (22) 683 yards off:
    'lowest level first' decides between journeys, not about this. In a capital the whole city is
    next door: live 20261231-071902 he bought boots there and left for the inn without a word to Anastasia.
    """
    from wotlkbuddy.questing.town_visit import city
    from wotlkbuddy.questing.teleport import city_at
    town=city(state,current) if getattr(state,'resources',None) is not None else None

    def near(quest_id):
        at=receiver_position(profile,quest_id)
        return at is not None and (at.distance_to(current.position)<=NEXT_DOOR_YARDS
                                   or town is not None and city_at(current.map_id,at)==town)
    far=tuple(q.quest_id for q in state.quests if not near(q.quest_id))
    ready=next_ready_profile_turnin(profile,state,
                                    excluded=(*excluded,*far,*active_delivery_deferrals(args,state)))
    if ready is None or town is None and local_batch_plan(args,profile,state,current,ready=ready) is not None:
        return None
    return ready


def hand_in_here(args,profile,state,current):
    """The hand-in next door that choose_ready_turnin will send him to, or None."""
    from wotlkbuddy.questing.death_hazards import risky_receivers
    from wotlkbuddy.questing.leveling_plan import hand_ins_waiting
    from wotlkbuddy.questing.escort import running_escort
    mode=getattr(args,'only',None)      # the look round town at the start of a run is 'train'; the next cycle hands in
    if (not getattr(profile,'steps',()) or running_escort(args,state) is not None
            or not (mode=='train' or mode=='objectives' and getattr(args,'_continuous_training_check',False))):
        return None
    return next_door(args,profile,state,current,excluded=risky_receivers(
        getattr(args,'_death_hazards',None),profile,state,current)|hand_ins_waiting(state))


def on_the_doorstep(profile,ready,lower,current,state):
    """The hand-in is nearer than the lower-level work, and not above his level: it comes first.

    Live 20261231-054609: 250 yards from Anastasia he set out for work 589 yards the other way.
    """
    if getattr(lower,'profile_step',None) is None or ready.level>state.player.level:
        return False
    return receiver_distance(profile,ready.quest_id,current.position)<=objective_distance(profile,lower,current,state)<inf


def ready_receivers(args,profile,state):
    """{quest id: (title, position)} of every hand-in he could make."""
    waiting=active_delivery_deferrals(args,state)
    return {q.quest_id:(q.title,place) for q in state.quests if q.complete and q.quest_id not in waiting
            and (place:=receiver_position(profile,q.quest_id)) is not None}


def choose_ready_turnin(args,profile,state,current,*,log,db=None):
    if not getattr(args,'_continuous_training_check',False) or args.only!='objectives':
        return next_ready_profile_turnin(profile,state)
    from wotlkbuddy.questing.escort import running_escort
    escort=running_escort(args,state)
    if escort is not None:
        # Live 20261221-030551: a fight broke off the follow, and the next
        # cycle went to hand in Rot Hide Origins, leaving Erland on his own.
        log(f'Escort {escort.title!r} is under way; hand-ins wait until he gets there')
        return None
    from wotlkbuddy.questing.timed_quests import next_step
    hurry,ready=next_step(args,profile,state,current)
    if hurry is not None:
        log(f'{hurry.title!r} has a time limit: it comes before everything else')
        return ready
    from wotlkbuddy.questing.death_hazards import risky_receivers
    from wotlkbuddy.questing.leveling_plan import hand_ins_waiting
    risky=risky_receivers(getattr(args,'_death_hazards',None),profile,state,current)|hand_ins_waiting(state)
    here=next_door(args,profile,state,current,excluded=risky)
    if here is not None:
        log(f'Handing in {here.title!r} first: its receiver is next door, '
            f'{receiver_distance(profile,here.quest_id,current.position):.0f}y away')
        return here
    resumed=resume_ready_delivery(args,profile,state,log=log)
    first=nearest_ready(profile,state,current,excluded=risky) if resumed is None else resumed
    if first is not None:
        from wotlkbuddy.questing.escort_session import escort_at_hand
        journey=receiver_distance(profile,first.quest_id,current.position)
        near=escort_at_hand(args,profile=profile,state=state,current=current,db=db,journey=journey) if journey<inf else None
        if near is not None:
            log(f'{near.title!r} first: {near.npc_name} is here, and the hand-in of {first.title!r} is {journey:.0f}y away')
            return None
    lower=lower_level_work(args,profile,state,current,first,db=db) if first is not None else None
    if lower is not None and on_the_doorstep(profile,first,lower,current,state):
        log(f'Handing in {first.title!r} first: it is nearer than {lower.title!r}')
        lower=None
    elif lower is None and first is not None:
        explain_lower_quests(args,profile,state,current,first,log)
    if lower is not None:
        levels={q.quest_id:q.level for q in state.quests}
        below=ready_below(profile,state,current,levels.get(lower.quest_id) or state.player.level,
                          excluded=(*risky,*active_delivery_deferrals(args,state)))
        if below is not None and not beside_him(profile,lower,below,current,state):
            log(f'Lowest level first: handing in {below.title!r} (level {levels.get(below.quest_id)}) '
                f'before {lower.title!r} (level {levels.get(lower.quest_id)}); receiver '
                f'{receiver_distance(profile,below.quest_id,current.position):.0f}y away')
            return below
        log(f'Lowest level first: {lower.title!r} (level {levels.get(lower.quest_id)}) '
            f'before handing in {first.title!r} (level {levels.get(first.quest_id)})'
            +(f'; that hand-in is above his level {state.player.level}, so work here comes first'
              if levels.get(first.quest_id,0)>state.player.level else ''))
        args._lower_first=lower.quest_id
        return None
    if resumed is not None and resumed.quest_id not in risky:
        from wotlkbuddy.questing.goal_commitment import remember_goal
        remember_goal(args,state,resumed.quest_id,'hand-in',log)
        return resumed
    excluded=set(active_delivery_deferrals(args,state))|risky
    if risky:
        log(f'Geographic death backoff: temporarily avoiding receivers {sorted(risky)}')
    ready=nearest_ready(profile,state,current,excluded=excluded)
    if ready is not None:
        plan=local_batch_plan(args,profile,state,current,ready=ready)
        if plan is not None:
            candidate=plan[1]
            log(f'Geographic quest batch: postponing {ready.title!r} receiver '
                f'{receiver_distance(profile,ready.quest_id,current.position):.1f}y away; '
                f'local quest {candidate.title!r}, nearest possible objective '
                f'{objective_distance(profile,candidate,current,state):.1f}y away')
            return None
    if ready is not None:
        distance=receiver_distance(profile,ready.quest_id,current.position)
        log(f'Quest decision: completed quest {ready.title!r} ({ready.quest_id}); '
            f'nearest eligible ready receiver (unknown receiver retains XML order), '
            f'estimated distance {distance:.1f}y; no eligible local batching override')
        from wotlkbuddy.questing.goal_commitment import remember_goal
        remember_goal(args,state,ready.quest_id,'hand-in',log)
    return ready


def postpone_completed_objective(args,profile,location,quest_id,report,log):
    if not getattr(args,'_continuous_training_check',False) or args.only!='objectives':
        return False
    state,current=location()
    if not any(q.quest_id==quest_id and q.complete for q in state.quests):
        return False
    plan=local_batch_plan(args,profile,state,current)
    if plan is None:
        return False
    distance=receiver_distance(profile,quest_id,current.position)
    if distance==inf:
        return False
    report['deferred_turnin']={'quest_id':quest_id,'next_local_quest_id':plan[1].quest_id}
    log(f'Geographic quest batch: quest {quest_id} complete; keeping reward pending '
        f'while finishing local quest {plan[1].quest_id}')
    return True


def active_delivery_deferrals(args,state,*,now=monotonic):
    """Hand-ins put off: those the leveling plan keeps for a higher level, and those whose way failed lately."""
    from wotlkbuddy.questing.leveling_plan import hand_ins_waiting
    return (*hand_ins_waiting(state),*failed_deliveries(args,state,now=now))


def failed_deliveries(args,state,*,now=monotonic):
    memory=getattr(args,'_delivery_deferrals',None)
    if not isinstance(memory,dict):
        return ()
    owner=state.player.guid
    ready={q.quest_id for q in state.quests}
    active=[]
    for key,expires in list(memory.items()):
        if key[0]!=owner:
            continue
        if key[1] not in ready or expires<=now():
            memory.pop(key,None)
        else:
            active.append(key[1])
    return tuple(active)


def receiver_route_is_blocked(exc):
    """A delivery route that cannot be walked now, as opposed to one that only
    needs resources first.  A resource-gated corridor refusal is the second: the
    driver recovers water in place and re-approaches, so parking the reward was
    what turned a drinkable pause into a walk away from the Dalaran crate camp
    (run 20261209-132051: refusal +20m18.6s, abandonment +20m18.8s, drink
    +20m33.2s)."""
    from wotlkbuddy.live.control import TaskInterrupted
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable, recoverable_hunt_failure
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable
    from wotlkbuddy.questing.hunt_routes import transient_pull_interruption
    if ('resource-gated corridor pack' in str(exc).lower()
            or transient_pull_interruption(exc)):
        return False
    return (isinstance(exc, (TaskInterrupted, EncounterRouteUnavailable, NpcTargetUnavailable))
            or recoverable_hunt_failure(exc))


def deliver_with_deferral(args,deliver,**kwargs):
    """Defer a failed reward journey, never discard its completed journal entry."""
    from wotlkbuddy.live.control import LiveControlError
    from wotlkbuddy.questing.return_turnin import DeliverySliceExpired
    from wotlkbuddy.questing.delivery_readiness import active_receiver_candidate
    resume=getattr(args,'_delivery_resume',None)
    memory=getattr(args,'_delivery_deferrals',None)
    if not isinstance(memory,dict):
        return deliver(**kwargs)
    initial=kwargs['capture']()
    owner=initial.player.guid
    qid=kwargs['quest_id']
    try:
        result=deliver(**kwargs)
        if isinstance(resume,dict) and resume.get(owner)==qid:
            resume.pop(owner,None)
        return result
    except DeliverySliceExpired:
        state=kwargs['capture']()
        driver=kwargs['driver']
        if (not state.truncated and state.player.guid==owner and not state.player.dead
                and not state.player.in_combat and not driver.emergency_stop_requested()
                and driver.wow_is_foreground()
                and active_receiver_candidate(kwargs['profile'],state,qid)):
            memory.pop((owner,qid),None)
            if isinstance(resume,dict):
                resume[owner]=qid
            kwargs['log'](f'Quest {qid}: delivery yielded with progress; retaining original receiver')
        raise
    except LiveControlError as exc:
        if isinstance(resume,dict) and resume.get(owner)==qid:
            resume.pop(owner,None)
        blocked=receiver_route_is_blocked(exc)
        driver=kwargs['driver']
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise
        state=kwargs['capture']()
        qid=kwargs['quest_id']
        if (not state.truncated and state.player.guid==initial.player.guid and
                (any(q.quest_id==qid and q.complete for q in state.quests)
                 or (kwargs.get('profile') is not None and
                     active_receiver_candidate(kwargs['profile'],state,qid)))):
            # No pause: the hand-in is tried again straight away from here.
            # (Repeated deaths near the receiver are handled by risky_receivers.)
            if state.player.dead or blocked:
                kwargs['log'](f'Quest {qid}: hand-in trip stopped ({exc}); reward kept, trying again from here')
                from wotlkbuddy.questing.stuck_exit import note_stuck_trip
                note_stuck_trip(state,exc,deferrals=memory,**kwargs)
            else:
                from wotlkbuddy.questing.stuck_exit import note_refusal
                note_refusal(state,exc,driver=driver,quest_id=qid,deferrals=memory,log=kwargs['log'])
        raise

