"""Compile unambiguous realm objectives for the existing verified executors.

Numeric credit, text and item associations are evidence, not permission to
guess scripted mechanics. Live journal names/counts remain mandatory.
"""
import re

from wotlkbuddy.questing.worlddata import MAP_YARDS
from wotlkbuddy.questing.combat import objective_progress
from wotlkbuddy.questing.profile import ObjectiveSpec, Source
from wotlkbuddy.questing.realm_object_spawns import object_search_points

# Around here first; the whole continent only for what has no place nearer.
# A second place far away must not blur the near one, nor a dropper there compete.
REACHES=(4000.,MAP_YARDS)


def nearest_reach(find):
    """find(radius) at the first reach where it finds anything, or None."""
    return next((found for r in REACHES if (found:=find(r))),None)


def creature_points(db,entry,current,radius):
    from wotlkbuddy.questing.worlddata import nearest_objective_spawns
    if hasattr(db,'_conn'):
        rows=nearest_objective_spawns(db,entry=entry,map_id=current.map_id,
            origin=current.position,hotspots=(),radius=600,limit=20)
        if not rows:
            rows=nearest_objective_spawns(db,entry=entry,map_id=current.map_id,
                origin=current.position,hotspots=(),radius=radius,
                limit=20,strategic=True)
    else:
        rows=sorted(db.find(entry,current.map_id,100),
                    key=lambda s:s.position.distance_to(current.position))
    return tuple(s.position for s in rows
                 if s.position.distance_to(current.position)<=radius)[:20]


def compile_row(obj,description,db,current,*,live=False,by_hand=False):
    kind=obj.get('type')
    name=obj.get('name','').strip()
    entry=int(obj.get('entry',0))
    count=int(obj.get('count',0))
    if not name or not 0<entry<2**24 or not 0<count<=200:
        return None
    if kind=='creature_credit':
        expected=name+' slain'
        # A generic credit or custom objective text is not a kill mechanic.
        if obj.get('text','').strip().casefold() not in ('',expected.casefold()):
            return None
        if not live and (not re.search(r'\b(kill|slay|defeat)\b',description)
                         or name.casefold() not in description):
            return None
        points=nearest_reach(lambda r:creature_points(db,entry,current,r))
        return (ObjectiveSpec('KillMob',entry,count,(Source('mob',entry,name),),
                              points,expected),('monster','kill','killmob')) if points else None
    if kind=='collect_item':
        return collection_row(obj,db,current)
    if kind=='gameobject_credit':
        # Authorize only explicit direct object clicks, not item/spell use,
        # escorts or scripted creature/gameobject credit. "Destroy" is a click
        # too when the quest hands him nothing to do it with.
        verbs='right-click|click|open|activate|interact with'+('|destroy' if by_hand else '')
        if not re.search(rf'\b(?:{verbs})\s+(?:the\s+)?'
                         +re.escape(name.casefold())+r'\b',description):
            return None
        expected=obj.get('text','').strip() or name
        points=nearest_reach(lambda r:object_search_points(db,entry,current,radius=r))
        return (ObjectiveSpec('UseObject',entry,count,(Source('gameobject',entry,name),),
                              points,expected),('object','event','monster','gameobject')) if points else None
    return None


def collection_row(obj,db,current):
    return nearest_reach(lambda radius:_collection_row(obj,db,current,radius))


def _collection_row(obj,db,current,radius):
    sources=[]
    points=[]
    for rel in obj.findall('QuestItemAssociation'):
        entry=int(rel.get('entry',0))
        name=rel.get('name','').strip()
        kind=rel.get('kind')
        if not name or not 0<entry<2**24:
            continue
        if kind=='creature':
            positions=creature_points(db,entry,current,radius)
            source=Source('mob',entry,name)
        elif kind=='gameobject':
            # Same reach as a clicked-object objective. Live: The Lich's
            # Identity's spellbook lies in Gunther's Books ~2600y from
            # Silverpine, and the 600y default left the quest unplanned.
            positions=object_search_points(db,entry,current,radius=radius)
            source=Source('gameobject',entry,name)
        else:
            continue
        if positions:
            sources.append(source)
            points.extend(positions)
    # Existing collection executor needs one unambiguous object identity
    # or a set of authorized creature sources, not a mixed source mode.
    if not sources or (any(s.kind=='gameobject' for s in sources) and len(sources)!=1):
        return None
    points=tuple(sorted(set(points),key=lambda p:p.distance_to(current.position))[:40])
    return (ObjectiveSpec('CollectItem',int(obj.attrib['entry']),int(obj.attrib['count']),
                          tuple(sources),points,obj.attrib['name']),('item',))


def match_journal(compiled,quest):
    """Bind by exact name/type/count before using any catalog numeric ID."""
    rows=list(compiled)
    result=[]
    if len(rows)!=len(quest.objectives):
        return None
    for journal in quest.objectives:
        progress=objective_progress(journal.description)
        name=journal.description.rpartition(':')[0].strip().casefold()
        matches=[(spec,kinds) for spec,kinds in rows
                 if journal.kind.lower() in kinds and progress is not None
                 and 0<=progress[0]<=progress[1]==spec.count
                 and name==spec.realm_journal_name.casefold()]
        if len(matches)!=1:
            return None
        match=matches[0]
        result.append(match[0])
        rows.remove(match)
    return tuple(result)


def supported_sequence(specs):
    modes=['object' if o.kind=='UseObject' or any(s.kind=='gameobject' for s in o.sources)
           else 'kill' if o.kind=='KillMob' else 'collect' for o in specs]
    # Object execution is one stage at a time, and after every stage the live
    # journal picks the next: kills and then objects fit together (Battle of
    # Hillsbrad, part two: five blacksmiths and a crate in the same smithy).
    # The hunt executor supports homogeneous objectives and kill-then-item
    # stage handoff.
    if 'object' in modes:
        return 'collect' not in modes and modes==sorted(modes)      # 'kill' < 'object'
    return modes==sorted(modes,key=lambda m:0 if m=='kill' else 1)


def compile_objectives(node,quest,db,current):
    req=node.find('Requirements').attrib
    raw=node.findall('Objectives/Objective')
    # 32 only says that a gameobject gives the credit, which the objective says itself.
    known=32 if any(o.get('type')=='gameobject_credit' for o in raw) else 0
    if (int(req.get('SpecialFlags',0))&~known
            or any(int(req.get(key,0)) for key in ('TimeAllowed','RequiredPlayerKills','SourceSpellID'))):
        return None
    if node.find('Objectives/QuestDropItem') is not None:
        return None  # hidden item prerequisite requires mechanic data
    if not raw:
        return None
    # A supplied delivery item is not a farming target.
    if (quest is None and len(raw)==1 and raw[0].get('type')=='collect_item'
            and int(raw[0].get('entry',0))==int(req.get('StartItem',0))
            and int(req.get('ProvidedItemCount',0))>=int(raw[0].get('count',1))
            and int(req.get('StartItem',0))>0):
        return ()
    description=(node.findtext('LogDescription') or '').casefold()
    by_hand=int(req.get('StartItem',0))==0
    compiled=[compile_row(o,description,db,current,live=quest is not None,by_hand=by_hand) for o in raw]
    if any(row is None for row in compiled):
        return None
    specs=match_journal(compiled,quest) if quest is not None else tuple(row[0] for row in compiled)
    return specs if specs and supported_sequence(specs) else None
