"""Adapt catalog-only quests to the existing verified execution interface.

The loaded zone profile remains the service/legacy-mechanic fallback. New
quests are admitted only when we can construct their full execution plan.
"""
from dataclasses import replace
from wotlkbuddy.horde.profile import OrderStep, QuestSpec
from wotlkbuddy.horde.quest_metadata import metadata_for

DISCOVERY_RADIUS=600.
RECEIVER_RADIUS=4000.


def local_relation_step(node,role,db,current):
    """Require a named creature relation and a bounded same-map spawn."""
    radius=DISCOVERY_RADIUS if role=='pickup' else RECEIVER_RADIUS
    candidates=[]
    for rel in node.findall('Giver' if role=='pickup' else 'Receiver'):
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


def delivery_objectives(node,quest):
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
    return None


def augment_profile(profile,state,current,db,log=lambda _:None):
    catalog=metadata_for(db)
    if not hasattr(catalog,'records') or state.truncated:
        return profile
    active={q.quest_id:q for q in state.quests}
    done={qid for qid,flag in state.quest_completions if flag}
    existing={s.quest_id for s in profile.steps if s.kind in ('pickup','turnin','objective')}
    new_steps=[]
    definitions=[]
    for qid,rule in catalog.items():
        if qid in existing or qid in done:
            continue
        quest=active.get(qid)
        if quest is None and not catalog.discovery_eligible(
                rule,state,set(active),done,recommended_level=False):
            continue
        node=catalog.records[qid]
        giver=local_relation_step(node,'pickup',db,current) if quest is None else None
        if quest is None and giver is None:
            continue
        receiver=local_relation_step(node,'turnin',db,current)
        if receiver is None:
            log(f'Realm catalog: eligible quest {qid} ({node.attrib["title"]}) deferred: no verified same-map receiver within travel budget')
            continue
        objectives=delivery_objectives(node,quest)
        if objectives is None:
            from wotlkbuddy.horde.realm_execution import compile_objectives
            objectives=compile_objectives(node,quest,db,current)
        if objectives is None:
            log(f'Realm catalog: eligible quest {qid} ({node.attrib["title"]}) deferred: objective plan not verified')
            continue
        if giver is not None:
            new_steps.append(giver)
        definitions.append(QuestSpec(qid,node.attrib['title'],objectives))
        new_steps.extend(OrderStep('objective',quest_id=qid,name=node.attrib['title'],
                          entry=o.entry,count=o.count,objective_type=o.kind) for o in objectives)
        new_steps.append(receiver)
    if not new_steps:
        return profile
    log(f'Realm catalog: {len(definitions)} additional locally executable quests')
    return replace(profile,quests=profile.quests+tuple(definitions),
                   steps=profile.steps+tuple(new_steps))


def eligible_giver_ids(profile,state,db,giver,map_id):
    """Recheck the same quest IDs immediately before walking and accepting."""
    from wotlkbuddy.horde.profile import condition_value
    from wotlkbuddy.horde.quest_metadata import character_tokens
    catalog=metadata_for(db)
    if not hasattr(catalog,'records'):
        return None
    active={q.quest_id for q in state.quests}
    done={qid for qid,flag in state.quest_completions if flag}
    race,cls=character_tokens(state)
    kind='gameobject' if giver.role=='object' else 'creature'
    return frozenset(step.quest_id for step in profile.steps
        if step.kind=='pickup' and step.supported and step.entry==giver.entry
        and catalog.giver_matches(step.quest_id,kind,giver.entry)
        and catalog.discovery_eligible(catalog.get(step.quest_id),state,active,done)
        and all(condition_value(expr,level=state.player.level,race=race,class_name=cls,
                  map_id=map_id,active_quests=active,completed_quests=done) is True
                for expr in step.conditions))


def prepare_realm_profile(profile,state,current,db,driver,log):
    profile=augment_profile(profile,state,current,db,log)
    driver.awareness.names.update({src.entry:src.name
        for quest in profile.quests for objective in quest.objectives
        for src in objective.sources if src.kind=='mob' and src.name})
    driver.awareness.names.update({step.entry:step.npc_name
        for step in profile.steps if step.entry and step.npc_name})
    log(f'NPC services and quest profile: {profile.name}; source: {profile.source_path}')
    return profile
