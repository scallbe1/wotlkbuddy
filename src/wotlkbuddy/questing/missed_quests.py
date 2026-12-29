"""Generic bounded catch-up over the selected profile and optional server metadata.

A missing history flag is not a completed quest or a proven available offer.
Only a verified live NPC offer and a new journal entry authorize acceptance.
"""
from dataclasses import dataclass
from math import inf
from wotlkbuddy.questing.npc_catalog import NpcDestination, quest_giver_position
from wotlkbuddy.questing.profile import condition_value
from wotlkbuddy.questing.quest_priority import quest_hotspots, zone_flag, locality_band
from wotlkbuddy.questing.quest_metadata import character_tokens,metadata_for,quest_eligible,active_predecessor_pending,catalog_giver_matches
from wotlkbuddy.questing.worlddata import distance_world

CATCHUP_RADIUS=600


def recovery_locality_band(distance):
    """Preserve level-first selection within an ordinary local sweep."""
    return 0 if distance<=CATCHUP_RADIUS else locality_band(distance)


@dataclass(frozen=True)
class RecoveryOffer:
    giver: NpcDestination
    quest_ids: frozenset[int]
    level_rank: float = inf
    zone_rank: int = 0


def offer_retry_due(memory, player, entry, now):
    key=(player.guid,player.level,entry)
    return (now-memory.get(key,float('-inf'))>=180 and
            now-memory.get(('no_offer',*key),float('-inf'))>=1800)


def earlier_same_giver_ready(profile,index,step,active,done):
    return not any(p.kind=='turnin' and p.entry==step.entry
                   and (p.quest_id not in done or p.quest_id in active)
                   for p in profile.steps[:index])


def candidate_rank(step,index,metadata,state,active,done,cutoff):
    rule=metadata.get(step.quest_id)
    if not catalog_giver_matches(metadata,step):
        return None
    if rule is not None:
        from wotlkbuddy.questing import leveling_plan
        if active_predecessor_pending(rule,active,done):
            return None
        # With a leveling plan the profile holds only what he is to take now, some of it above his level.
        if leveling_plan.active() is None and not quest_eligible(metadata,rule,state,active,done):
            return None
        return (rule.level if rule.level>0 else state.player.level,index)
    # Without a world export, earlier profile order is a route hint only.
    # Do not claim a level or infer availability from profile ordering.
    return (inf,index) if index<cutoff else None


def recovery_offers(profile,state,current,db,memory,*,now,metadata=None,radius=CATCHUP_RADIUS,waiting=()):
    """Discover missed opportunities on any supported profile/map/class."""
    if not radius >= 30:
        raise ValueError('Quest discovery radius too small')
    if (profile is None or db is None or state.truncated or state.player.dead
            or state.player.in_combat or not state.player.guid
            or len(state.quests)>=23 or getattr(state,'resources',None) is None):
        return ()
    # A finished quest is handed in before picking up anything of its level
    # or above; a lower-level pickup still comes first (lowest level first:
    # Escorting Erland, 11, waited behind two level 17 hand-ins and three
    # quests of 20-22 in live 20261221-010933 and was never fetched).
    # Only a hand-in he can make: Sample for Helbrim (15, receiver in the
    # Barrens) sat finished with no turn-in step and held back Until Death
    # Do Us Part (15) all night. waiting: hand-ins set aside after he got stuck on the way.
    stranded=({s.quest_id for s in profile.steps if s.kind=='pickup'}
              -{s.quest_id for s in profile.steps if s.kind=='turnin'})
    ready=[getattr(q,'level',None) or 0 for q in state.quests
           if q.complete and q.quest_id not in stranded and q.quest_id not in waiting]
    below=min(ready) if ready else inf
    race,cls=character_tokens(state)
    if not race or not cls:
        return ()
    active={q.quest_id for q in state.quests}
    done={qid for qid,complete in state.quest_completions if complete}
    unfinished={q.quest_id for q in state.quests if not q.complete}
    cutoff=next((i for i,s in enumerate(profile.steps)
                 if s.kind in ('objective','turnin') and s.quest_id in unfinished),
                len(profile.steps))
    metadata=metadata_for(db) if metadata is None else metadata
    grouped={}
    for index,step in enumerate(profile.steps):
        if (step.kind!='pickup' or not step.supported or step.quest_id<=0
                or step.quest_id in active|done or not step.npc_name or step.entry<=0):
            continue
        rank=candidate_rank(step,index,metadata,state,active,done,cutoff)
        if rank is None or (ready and rank[0]>=below) or not earlier_same_giver_ready(profile,index,step,active,done):
            continue
        if any(condition_value(expr,level=state.player.level,race=race,class_name=cls,
                               map_id=current.map_id,active_quests=active,completed_quests=done)
               is not True for expr in step.conditions):
            continue
        if not offer_retry_due(memory,state.player,step.entry,now):
            continue
        if getattr(step,'giver_type',None)=='object':
            # Game-object givers have no creature spawn row; the profile
            # step's own coordinates are the verified destination.
            position=step.world_position
            role='object'
        else:
            position=quest_giver_position(db,step,map_id=current.map_id,
                                         origin=current.position,radius=radius)
            role='quest'
        if position is None:
            continue
        distance=distance_world(current.position,position)
        source=('profile name + quest relation + local spawn DB' if step.world_position is None
                else 'profile quest discovery with server spawn verification')
        giver=NpcDestination(step.npc_name,step.entry,position,distance,source,role)
        key=(step.entry,position.x,position.y,position.z)
        # Current location first; profile zone is only a tie-breaker
        # within the same distance band.
        points=quest_hotspots(profile,step.quest_id) or [position]
        score=(recovery_locality_band(distance),zone_flag(profile,points),rank[0],distance,rank[1])
        if key not in grouped:
            grouped[key]=(giver,{step.quest_id},score)
        else:
            old,ids,best=grouped[key]
            grouped[key]=(old,ids|{step.quest_id},min(best,score))
    return tuple(RecoveryOffer(giver,frozenset(ids),score[2],score[1])
                 for giver,ids,score in sorted(grouped.values(),key=lambda x:x[2]))

