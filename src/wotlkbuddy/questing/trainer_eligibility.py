"""Local training priority and optional authoritative trainer spell eligibility."""
import csv
from pathlib import Path

AUTO_TRAIN_ROUTE_YARDS=300.


def trainer_levels(db,*,spell_ids=()):
    path=getattr(db,'path',None)
    if path is None:
        return None
    source=Path(path).parent/'MageTrainerSpells.local.tsv'
    if not source.is_file():
        return None
    result={}
    with source.open(encoding='utf-8-sig',newline='') as stream:
        for row in csv.DictReader(stream,delimiter='\t'):
            entry,level=int(row['entry']),int(row['required_level'])
            if entry<=0 or not 0<=level<=80:
                raise ValueError('Invalid realm trainer row')
            if not spell_ids or int(row['spell']) in spell_ids:
                result.setdefault(entry,set()).add(level)
    return result if spell_ids else result or None


def remember_empty_trainer(driver,state,trainer):
    memory=getattr(driver,'empty_trainer_audits',None)
    if not isinstance(memory,dict):
        memory={}
        driver.empty_trainer_audits=memory
    memory[(state.player.guid,trainer.entry)]=state.player.level


def eligible_trainers(trainers,db,state,goal,driver):
    """Filter by actual rank coverage where realm catalog exists."""
    levels=trainer_levels(db)
    memory=getattr(driver,'empty_trainer_audits',{})
    level=state.player.level
    from wotlkbuddy.combat.mage_hotbar import outdated_damage_ranks
    gaps=outdated_damage_ranks(state)
    floor=goal.level if goal is not None and not goal.pending and goal.level<level and not gaps else 0
    # Ranks are owed at the level the audit ran at, which is not necessarily
    # the character's current level.
    band=goal.level if goal is not None else level
    export_top=max((r for ranks in (levels or {}).values() for r in ranks),default=0)
    # An export that stops below the levels in question cannot say a trainer
    # has nothing to teach. The live one ended at level 4 and filtered out
    # every trainer at level 17, so the owed level 16 spells were never bought.
    # Same reason for the band: an export that never reaches level 20 cannot
    # call a trainer an early-level trainer.
    if levels is not None and (export_top<=floor or export_top<band):
        levels=None
    needed=trainer_levels(db,spell_ids=tuple(sid for _,sid in gaps.values())) if gaps else None
    # Incomplete realm exports must not exclude all trainers. When exact
    # coverage exists, prefer trainers offering the actual missing rank.
    if needed:
        trainers=tuple(t for t in trainers if any(r<=level for r in needed.get(t.entry,())))
    return tuple(t for t in trainers
        if memory.get((state.player.guid,t.entry))!=level and
        (levels is None or (any(floor<r<=level for r in levels.get(t.entry,()))
         # A catalogue that stops below the level being trained is an
         # early-level town's trainer. Isabella (2124) sells six spells up to
         # level 6 and was chosen for a level 20 rank, so the run walked 1.3 km
         # toward a trainer who could never sell it. The floor test above only
         # fires when the audit level is below the character's; this covers the
         # case where they are equal, which is every level-up audit.
         and max(levels.get(t.entry,()),default=0)>=band)))


def by_travel_time(trainers,*,state,where,nav,driver,spawns):
    """(trainers he knows a way to, quickest first; the rest), without those behind an unknown lift.

    Live 20261227-040901: standing in Ashenvale with his Hearthstone ready he
    chose the three mages of Thunder Bluff in turn, the nearest in a straight
    line, 9000 yards off by land. Orgrimmar has a road to its gate.
    """
    from wotlkbuddy.live.transport_route import transport_edges
    from wotlkbuddy.navigation.route_planner import _route
    from wotlkbuddy.questing.hearth_travel import HEARTH_SECONDS,bound_anchor,quickest_seconds
    from wotlkbuddy.questing.teleport import TELEPORT_SECONDS,castable
    starts=[(0.,where.position)]
    memory=getattr(driver,'hearth_memory',None)
    hearth=getattr(state,'hearth',None)
    if isinstance(memory,dict) and hearth is not None and hearth.cooldown_remaining==0:
        inn=bound_anchor(state,where,memory,spawns)
        if inn is not None:
            starts.append((HEARTH_SECONDS,inn[1]))
    starts+=[(TELEPORT_SECONDS,t.landing) for t in castable(state) if t.map_id==where.map_id]
    places,known,rest={},[],[]
    for trainer in trainers:
        p=trainer.position
        near=next((k for k in places if k.distance_to(p)<=150.),None)    # one town, one answer
        if near is None:
            times=[wait+t for wait,start in starts if (t:=quickest_seconds(
                nav,where.map_id,start,p,state=state,driver=driver)) is not None]
            lift=not times and bool(transport_edges(_route(nav,where.map_id,[where.position,p]) or ()))
            near,places[p]=p,(min(times,default=None),lift)
        seconds,lift=places[near]
        if seconds is not None:
            known.append((seconds,trainer))
        elif not lift:
            rest.append(trainer)
    return tuple(t for _,t in sorted(known,key=lambda k:k[0])),tuple(rest)


def widening_trainers(*,profile,db,where,profiles_root,catalog,state,goal,driver,nav=None):
    """Widen the search until a trainer that teaches an owed rank turns up.

    service_candidates stops at the first radius holding any trainer at all.
    A nearby trainer with nothing to teach (another class, First Aid) then
    hid Cain Firesong 2100 y away, and owed level 18 spells were skipped
    with no log line. Filter each radius before widening.
    """
    from wotlkbuddy.questing.service_travel import LOCAL_RADIUS, SERVICE_RADIUS, TRAINER_RADIUS
    from wotlkbuddy.questing.teleport import castable
    found,maybe=(),()
    # With a portal the quickest one may be far off: live 20261228-144543 he set out by Hearthstone,
    # two flights and the lift for Thunder Bluff; the portal lands beside the mages of Orgrimmar.
    portal=nav is not None and castable(state)
    for radius in (TRAINER_RADIUS,) if portal else (LOCAL_RADIUS,SERVICE_RADIUS,TRAINER_RADIUS):
        from wotlkbuddy.live.world_position import observed_race_token
        found=tuple(catalog(profile=profile,spawns=db,origin=where.position,map_id=where.map_id,
                            role='train',profiles_root=profiles_root,radius=radius,
                            race=observed_race_token(state)))
        candidates=eligible_trainers(found,db,state,goal,driver)
        if candidates and nav is not None:
            known,rest=by_travel_time(candidates,state=state,where=where,nav=nav,driver=driver,spawns=db)
            if known:
                return found,known
            maybe=maybe or rest
        elif candidates:
            return found,candidates
    return found,maybe


def automatic_training_candidate(args,profile,profiles_root,location,db,nav,driver,goal,log,*,essential=False):
    """Keep routine training local, but allow verified essential service travel."""
    from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
    state,where=location()
    if not essential and active_delivery_deferrals(args,state):
        log('Training deferred: resolve interrupted quest delivery before optional travel')
        return None
    found,candidates=widening_trainers(profile=profile,db=db,where=where,profiles_root=profiles_root,
        catalog=nearby_service_npcs,state=state,goal=goal,driver=driver,nav=nav)
    if not candidates:
        # This used to return silently: owed level 18 training simply never
        # happened, with nothing in the log to say why.
        log(f'Training deferred: {len(found)} trainer(s) in service range '
            f'({", ".join(f"{t.name} {t.entry}" for t in found[:4]) or "none"}); '
            f'none he can get to teaches a rank above level {goal.level if goal else "?"} up to {state.player.level}'
            + (' (essential)' if essential else ''))
        return None
    candidate=candidates[0]
    try:
        path=nav.find_path(where.map_id,where.position,candidate.position)
        length=sum(a.distance_to(b) for a,b in zip(path,path[1:])) if path else float('inf')
    except (OSError,ValueError,RuntimeError,TimeoutError):
        length=float('inf')
    if essential:
        # Owed spells come before questing. A single mesh query over 2000 y
        # often comes back partial; the service visit plans its own segmented
        # route (with Hearthstone/flight shortcuts) and reports a real failure.
        log(f'Essential training: {candidate.name} {candidate.entry}, '
            + (f'{length:.0f}y mesh route' if length!=float('inf') else 'long route planned in segments')
            + '; going before quest work')
        return candidate
    if not training_route_acceptable(path if length!=float('inf') else None,where.position,candidate.position,essential=essential):
        log(f'Training deferred: {candidate.name} requires a remote/unverified route; continue questing')
        return None
    return candidate


def training_route_acceptable(path,origin,destination,*,essential=False):
    """Require a connected route with corroborated endpoints, regardless of priority."""
    from math import isfinite
    if not path or path[0].distance_to(origin)>5 or path[-1].distance_to(destination)>5:
        return False
    length=sum(a.distance_to(b) for a,b in zip(path,path[1:]))
    return isfinite(length) and (essential or length<=AUTO_TRAIN_ROUTE_YARDS)
