"""Translate authoritative numeric quest requirements into candidate objectives.

A credit entry is not necessarily a kill or use action: scripted credits,
escorts and interaction prerequisites must be independently classified.
Never authorize combat or create a runnable profile from numeric slots alone.
"""
from pathlib import Path
from wotlkbuddy.questing.quest_requirements import load_quest_requirements
from wotlkbuddy.questing.quest_relations import load_quest_relations
from wotlkbuddy.questing.combat import objective_progress


def realm_objective_candidates(db,state,map_id,origin=None):
    path=getattr(db,'path',None)
    if not isinstance(path,(str,Path)):
        return []
    root=Path(path).parent
    if not (root/'QuestObjectives.local.tsv').is_file():
        return []
    requirements=load_quest_requirements(root)
    relations=(load_quest_relations(root) if (root/'QuestRelations.local.tsv').is_file()
               else None)
    result=[]
    for quest in state.quests:
        if quest.complete or quest.quest_id not in requirements:
            continue
        row=requirements[quest.quest_id]
        objectives=[]
        for spec in row.objectives:
            if not spec.entry or not spec.count:
                continue
            candidate=dict(kind=spec.kind,entry=spec.entry,count=spec.count,slot=spec.slot)
            # Match count/type to the live journal only as a diagnostic.
            # Equal-count objectives remain ambiguous until names/IDs bind.
            kinds={'creature_credit':('monster','kill','killmob'),
                   'gameobject_credit':('object','gameobject'),
                   'item':('item',)}.get(spec.kind,())
            matches=[o.index for o in getattr(quest,'objectives',())
                     if o.kind.lower() in kinds and
                     (objective_progress(o.description) or (None,None))[1]==spec.count]
            candidate['matching_journal_indices']=matches
            if spec.kind=='creature_credit' and callable(getattr(db,'find',None)):
                spawns=db.find(spec.entry,map_id,100)
                if origin is not None:
                    spawns=sorted(spawns,key=lambda s:s.position.distance_to(origin))
                candidate['spawn_search_points']=[[s.x,s.y,s.z] for s in spawns[:5]]
            objectives.append(candidate)
        result.append(dict(quest_id=quest.quest_id,title=quest.title,
                           objectives=objectives,anomalies=list(row.anomalies),
                           timed=bool(row.time_allowed),player_kills=row.player_kills,
                           enders=[dict(kind=r.kind,entry=r.entry)
                                   for r in relations.for_quest(quest.quest_id)
                                   if r.role=='ender'] if relations else [],
                           executable=False))
    return result
