"""Adapt catalog-only quests to the existing verified execution interface.

The loaded zone profile remains the service/legacy-mechanic fallback. New
quests are admitted only when we can construct their full execution plan.
"""
from dataclasses import replace
from functools import lru_cache
from importlib import resources
from wotlkbuddy.questing.escort import escort_definition
from wotlkbuddy.questing.group_quests import is_group_quest, not_for_him, takes
from wotlkbuddy.questing.profile import OrderStep, QuestSpec
from wotlkbuddy.live.faction_catalog import character_team
from wotlkbuddy.questing.quest_metadata import metadata_for

DISCOVERY_RADIUS=600.
NEW_QUEST_YARDS=4000.        # how far he goes for a quest he does not have yet


PICKUP_LEVEL_MARGIN=2


@lru_cache(maxsize=1)
def enemy_givers():
    """(team, entry) of quest givers of the other side, or in its towns."""
    text=resources.files('wotlkbuddy.questing').joinpath('enemy_givers.tsv').read_text('utf-8')
    return frozenset((c[0],int(c[1])) for c in (line.split('\t') for line in text.splitlines()) if len(c)==2)


def object_step(node,role,rel,db,current,radius):
    """A pickup or hand-in at a quest object (Dusty Shelf, a Wanted poster) with one known spot.

    Live 20261213-212047: The Hidden Niche was complete, but its receiver is a
    shelf, not a creature, so it was 'deferred: no verified same-map
    receiver' and Tras set off for Hillsbrad instead. Live 20261223-182326: two
    Wanted posters in Tarren Mill, ten yards from where he stood, were never
    read, because only creatures counted as givers.
    """
    from wotlkbuddy.questing.realm_object_spawns import object_search_points
    from wotlkbuddy.questing.object_rewards import enabled
    entry=int(rel.get('entry',0))
    points=object_search_points(db,entry,current,radius) if entry>0 and (role=='pickup' or enabled()) else ()
    if not points or any(p.distance_to(points[0])>10 for p in points):
        return None
    return OrderStep(role,quest_id=int(node.attrib['id']),name=node.attrib['title'],
                     entry=entry,npc_name=rel.attrib['name'],world_position=points[0],
                     giver_type='object')


def local_relation_step(node,role,db,current,pickup_radius=DISCOVERY_RADIUS):
    """Require a named creature or object relation and a same-map spawn: within reach, or for a hand-in anywhere."""
    if role=='pickup':
        return _relation_step(node,role,db,current,pickup_radius)
    from wotlkbuddy.questing.realm_execution import nearest_reach
    return nearest_reach(lambda radius:_relation_step(node,role,db,current,radius))


def _relation_step(node,role,db,current,radius):
    candidates=[]
    for rel in node.findall('Giver' if role=='pickup' else 'Receiver'):
        if rel.get('kind')=='gameobject' and rel.get('name'):
            step=object_step(node,role,rel,db,current,radius)
            if step is not None:
                candidates.append(step)
            continue
        if rel.get('kind')!='creature' or not rel.get('name'):
            continue
        entry=int(rel.get('entry',0))
        if entry<=0:
            continue
        points=db.find(entry,current.map_id,100)
        if len(points)>=100:
            continue
        nearby=[s.position for s in points
                if s.position.distance_to(current.position)<=radius]
        if not nearby:
            continue
        position=min(nearby,key=lambda p:p.distance_to(current.position))
        if any(p.distance_to(position)>10 for p in nearby):
            continue
        step=OrderStep(role,quest_id=int(node.attrib['id']),name=node.attrib['title'],
                       entry=entry,npc_name=rel.attrib['name'],world_position=position)
        candidates.append(step)
    return min(candidates,key=lambda s:s.world_position.distance_to(current.position),default=None)


def delivery_objectives(node,quest,state):
    """Accept only explicit plain talk/delivery quests with no numeric work."""
    req=node.find('Requirements').attrib
    objectives=node.findall('Objectives/Objective')
    if any(int(req.get(key,0)) for key in ('TimeAllowed','RequiredPlayerKills','SpecialFlags')):
        return None
    text=(node.findtext('LogDescription') or '').strip().casefold()
    if (len(objectives)==1 and objectives[0].get('type')=='no_numeric_objective'
            and text.startswith(('speak to ','speak with ','talk to ','report to ','return to '))):
        return ()
    # A live completed quest has already satisfied all objective mechanics.
    if quest is not None and quest.complete:
        return ()
    from wotlkbuddy.questing.quest_sets import all_made
    return () if all_made(int(node.attrib['id']),state) else None


def lower_quests_on_the_way(profile,state,current,db,log=lambda _:None):
    """Quests below his lowest work whose giver is nearer than the nearest of that work.

    Live 20261228-063455: he stood in Ratchet and left for eggs 2600 yards off (22);
    Gilthares, with one of level 20, was 1150 yards away, past the 600 he looks for new ones.
    """
    spots={q.quest_id:[p for o in q.objectives for p in getattr(o,'hotspots',())] for q in profile.quests}
    work=[(q.level,min(p.distance_to(current.position) for p in spots[q.quest_id]))
          for q in state.quests if not q.complete and q.level>0 and spots.get(q.quest_id)
          and not not_for_him(q.quest_id,state.player.level)]
    if not work:
        return profile
    ready=[s.world_position.distance_to(current.position) for s in profile.steps if s.kind=='turnin'
           and s.world_position is not None and any(q.complete and q.quest_id==s.quest_id for q in state.quests)]
    nearest=min((*(yards for _,yards in work),*ready))
    if nearest<=DISCOVERY_RADIUS:
        return profile
    return augment_profile(profile,state,current,db,log,pickup_radius=min(nearest,NEW_QUEST_YARDS),
                           below=min(level for level,_ in work))


def augment_profile(profile,state,current,db,log=lambda _:None,*,pickup_radius=DISCOVERY_RADIUS,below=None):
    catalog=metadata_for(db)
    if not hasattr(catalog,'records') or state.truncated:
        return profile
    from wotlkbuddy.questing import leveling_plan
    active={q.quest_id:q for q in state.quests}
    done={qid for qid,flag in state.quest_completions if flag}
    existing={s.quest_id for s in profile.steps if s.kind in ('pickup','turnin','objective')}
    new_steps=[]
    definitions=[]
    pickup_only=[]
    team=character_team(state)
    for qid,rule in catalog.items():
        if qid in existing or qid in done or is_group_quest(qid):
            continue
        quest=active.get(qid)
        if quest is None and leveling_plan.active() and (not leveling_plan.fits(rule.level,state.player.level)
                                                         or not takes(qid,state.player.level)):
            continue
        if below is not None and (quest is not None or not 0<rule.level<below):
            continue
        if quest is None and not catalog.discovery_eligible(
                rule,state,set(active),done,recommended_level=False):
            continue
        node=catalog.records[qid]
        giver=local_relation_step(node,'pickup',db,current,pickup_radius) if quest is None else None
        if quest is None and (giver is None or (
                not int(node.get('raceMask') or 0) and (team,giver.entry) in enemy_givers()) or (
                giver.giver_type=='object' and giver.world_position.distance_to(current.position)>DISCOVERY_RADIUS)):
            continue
        receiver=local_relation_step(node,'turnin',db,current)
        if receiver is None:
            log(f'Realm catalog: eligible quest {qid} ({node.attrib["title"]}) deferred: no verified same-map receiver within travel budget')
            continue
        objectives=delivery_objectives(node,quest,state)
        if objectives is None:
            from wotlkbuddy.questing.realm_execution import compile_objectives
            objectives=compile_objectives(node,quest,db,current)
            if (objectives is None and quest is None
                    and int(node.attrib.get('level',0))<=state.player.level+PICKUP_LEVEL_MARGIN):
                from wotlkbuddy.questing.quest_ways import plan_before_accepting
                objectives=plan_before_accepting(node,db,current)
        if objectives is None:
            if (quest is None and leveling_plan.active() is None and (
                    giver.world_position.distance_to(current.position)<=DISCOVERY_RADIUS
                    or escort_definition(node) is not None) and int(node.attrib.get('level',0))<=state.player.level+PICKUP_LEVEL_MARGIN):
                # Accept what the giver offers even before its objectives can be
                # planned: live, Anastasia Hartwell offered the Mage quest
                # 'Investigate the Alchemist Shop' right after a turn-in and the
                # bot walked away. The quest waits in the journal (like an
                # escort) until it can be planned or the player does it.
                log(f'Realm catalog: accepting quest {qid} ({node.attrib["title"]}) from {giver.npc_name}; objective plan not verified yet')
                pickup_only.append(giver)
                continue
            log(f'Realm catalog: eligible quest {qid} ({node.attrib["title"]}) deferred: objective plan not verified')
            continue
        if giver is not None:
            new_steps.append(giver)
        definitions.append(QuestSpec(qid,node.attrib['title'],objectives))
        new_steps.extend(OrderStep('objective',quest_id=qid,name=node.attrib['title'],
                          entry=o.entry,count=o.count,objective_type=o.kind) for o in objectives)
        new_steps.append(receiver)
    new_steps.extend(pickup_only)
    if not new_steps:
        return profile
    log(f'Realm catalog: {len(definitions)} additional locally executable quests'
        + (f', {len(pickup_only)} to accept for later' if pickup_only else ''))
    return replace(profile,quests=profile.quests+tuple(definitions),
                   steps=profile.steps+tuple(new_steps))


def eligible_giver_ids(profile,state,db,giver,map_id):
    """Recheck the same quest IDs immediately before walking and accepting."""
    from wotlkbuddy.questing.profile import condition_value
    from wotlkbuddy.questing.quest_metadata import character_tokens
    catalog=metadata_for(db)
    if not hasattr(catalog,'records'):
        return None
    active={q.quest_id for q in state.quests}
    done={qid for qid,flag in state.quest_completions if flag}
    race,cls=character_tokens(state)
    kind='gameobject' if giver.role=='object' else 'creature'
    return frozenset(step.quest_id for step in profile.steps
        if step.kind=='pickup' and step.supported and step.entry==giver.entry
        and takes(step.quest_id,state.player.level,catalog.records.get(step.quest_id))
        and catalog.giver_matches(step.quest_id,kind,giver.entry)
        and catalog.discovery_eligible(catalog.get(step.quest_id),state,active,done)
        and all(condition_value(expr,level=state.player.level,race=race,class_name=cls,
                  map_id=map_id,active_quests=active,completed_quests=done) is True
                for expr in step.conditions))


def classify_profile_receivers(profile,db,*,active_ids=(),log=lambda _:None):
    """Do not send an NPC executor to an object with the same numeric entry.

    Prefer realm XML relations, with a local TSV fallback when the XML is absent.
    Unknown legacy relations retain their prior behavior. Object turn-ins require
    a separate verified gameobject reward executor and are not supported yet.
    """
    from pathlib import Path
    from wotlkbuddy.questing.quest_relations import load_quest_relations
    catalog=metadata_for(db)
    records=getattr(catalog,'records',{})
    local=None
    path=getattr(db,'path',None)
    if isinstance(path,(str,Path)) and not records:
        directory=Path(path).parent
        if any((directory/name).is_file() for name in
               ('QuestRelations.local.tsv','QuestRelations.tsv')):
            local=load_quest_relations(directory)
    steps=[]
    for step in profile.steps:
        if step.kind!='turnin':
            steps.append(step)
            continue
        node=records.get(step.quest_id)
        if node is not None:
            kinds={rel.get('kind') for rel in node.findall('Receiver')
                   if int(rel.get('entry',0))==step.entry}
        elif local is not None:
            kinds={rel.kind for rel in local.for_quest(step.quest_id)
                   if rel.role=='ender' and rel.entry==step.entry}
        else:
            kinds=set()
        if step.giver_type=='object' or ('gameobject' in kinds and 'creature' not in kinds):
            from wotlkbuddy.questing.object_rewards import enabled
            verified=(enabled() and 'gameobject' in kinds and 'creature' not in kinds
                      and step.world_position is not None and bool(step.npc_name))
            step=replace(step,giver_type='object',supported=verified,
                         detail='Experimental gameobject reward' if verified else
                         'Gameobject receiver: verified reward interaction not enabled')
            if step.quest_id in active_ids and not verified:
                log(f'Quest {step.quest_id}: {step.npc_name} is a gameobject receiver; '
                    'deferred without NPC travel until object reward interaction is supported')
        steps.append(step)
    return replace(profile,steps=tuple(steps))


def on_this_continent(profile,map_id,log):
    """Without the quests and places of a profile that is for the other continent.

    Its coordinates mean nothing here. Live 20261229-053000: at level 30 the Hillsbrad profile came
    up in Kalimdor, and he searched the Barrens and Stonetalon for Hillsbrad's flowers for an hour.
    """
    from pathlib import Path
    from wotlkbuddy.questing.crossing import profile_map
    meant=profile_map(profile.source_path) if Path(profile.source_path).is_file() else None
    if meant is None or meant==map_id:
        return profile
    log(f'{profile.name} is for the other continent; its places are not looked for here')
    return replace(profile,quests=(),vendors=(),steps=())


def with_known_ways(profile,state,current,db,driver,log=lambda _:None):
    """The profile with everything written down about how to do the quests he has."""
    from wotlkbuddy.questing.capture_quests import with_capture_objectives
    from wotlkbuddy.questing.drop_objectives import with_drop_objectives
    from wotlkbuddy.questing.quest_ways import with_quest_ways
    driver.followup_catalog=metadata_for(db)
    profile=with_capture_objectives(profile,state,driver.followup_catalog)
    profile=with_drop_objectives(profile,state,driver.followup_catalog,log)
    from wotlkbuddy.questing.quest_vendor import with_sellers
    return with_sellers(with_quest_ways(profile,state,current,db,log),state,current,db,log)


def prepare_realm_profile(profile,state,current,db,driver,log,*,profiles_root=None,args=None):
    profile=on_this_continent(profile,current.map_id,log)
    if profiles_root is not None and not state.truncated:
        from wotlkbuddy.questing.journal_profiles import supplement_active_journal
        profile=supplement_active_journal(profile,state,current,db,profiles_root,log)
    from wotlkbuddy.questing import leveling_plan,pace
    plan,chosen=leveling_plan.active(),None
    if plan is not None and not state.truncated:
        from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
        from wotlkbuddy.questing.quest_priority import active_deferrals
        work=with_known_ways(augment_profile(profile,state,current,db),state,current,db,driver)
        aside=(*active_delivery_deferrals(args,state),*active_deferrals(state,getattr(args,'_quest_deferrals',None)))
        chosen=pace.settle(plan,work,state,db,current.map_id,position=current.position,waiting=aside,log=log)
    profile=leveling_plan.with_stage(profile,state,current.map_id,db,log,chosen)
    profile=classify_profile_receivers(profile,db,active_ids={q.quest_id for q in state.quests},log=log)
    profile=augment_profile(profile,state,current,db,log)
    if plan is not None and pace.finishing():
        profile=pace.beside(profile,state,db,current.map_id,current.position)
    from wotlkbuddy.questing.crossing import workable
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals
    if leveling_plan.active() is None and not state.truncated and not workable(profile,state,active_delivery_deferrals(args,state)):
        # Nothing in the journal to work on now: look for quests further afield.
        profile=augment_profile(profile,state,current,db,pickup_radius=NEW_QUEST_YARDS)
    elif not state.truncated and not (plan is not None and pace.finishing()):
        profile=lower_quests_on_the_way(profile,state,current,db)
    profile=with_known_ways(profile,state,current,db,driver,log)
    driver.awareness.names.update({src.entry:src.name
        for quest in profile.quests for objective in quest.objectives
        for src in objective.sources if src.kind=='mob' and src.name})
    driver.awareness.names.update({step.entry:step.npc_name
        for step in profile.steps if step.entry and step.npc_name and step.giver_type!='object'})
    log(f'NPC services and quest profile: {profile.name}; source: {profile.source_path}')
    return profile
