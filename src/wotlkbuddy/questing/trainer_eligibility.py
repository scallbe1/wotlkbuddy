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


def widening_trainers(*,profile,db,where,profiles_root,catalog,state,goal,driver):
    """Widen the search until a trainer that teaches an owed rank turns up.

    service_candidates stops at the first radius holding any trainer at all.
    A nearby trainer with nothing to teach (another class, First Aid) then
    hid Cain Firesong 2100 y away, and owed level 18 spells were skipped
    with no log line. Filter each radius before widening.
    """
    from wotlkbuddy.questing.service_travel import LOCAL_RADIUS, SERVICE_RADIUS, TRAINER_RADIUS
    found=()
    for radius in (LOCAL_RADIUS,SERVICE_RADIUS,TRAINER_RADIUS):
        from wotlkbuddy.live.world_position import observed_race_token
        found=tuple(catalog(profile=profile,spawns=db,origin=where.position,map_id=where.map_id,
                            role='train',profiles_root=profiles_root,radius=radius,
                            race=observed_race_token(state)))
        candidates=eligible_trainers(found,db,state,goal,driver)
        if candidates:
            return found,candidates
    return found,()


def automatic_training_candidate(args,profile,profiles_root,location,db,nav,driver,goal,log,*,essential=False):
    """Keep routine training local, but allow verified essential service travel."""
    from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
    state,where=location()
    if not essential and active_delivery_deferrals(args,state):
        log('Training deferred: resolve interrupted quest delivery before optional travel')
        return None
    found,candidates=widening_trainers(profile=profile,db=db,where=where,profiles_root=profiles_root,
        catalog=nearby_service_npcs,state=state,goal=goal,driver=driver)
    if not candidates:
        # This used to return silently: owed level 18 training simply never
        # happened, with nothing in the log to say why.
        log(f'Training deferred: {len(found)} trainer(s) in service range '
            f'({", ".join(f"{t.name} {t.entry}" for t in found[:4]) or "none"}); '
            f'none teaches a rank above level {goal.level if goal else "?"} up to {state.player.level}'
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
