"""Conservative AzerothCore quest availability: unknown is not permission.

PrevQuestID and reverse NextQuestID are alternate prerequisite links;
RewardNextQuest is a separate active-chain exclusion, not a prerequisite.
"""
from wotlkbuddy.questing.quest_metadata import character_tokens, CLASSES, RACES


def chain_ready(catalog,rule,active,done,state):
    qid=rule.quest_id
    req=catalog.records[qid].find('Requirements').attrib
    predecessors=set(catalog.previous_links.get(qid,()))
    if rule.previous:
        predecessors.add(rule.previous)
    if predecessors and not any(catalog.predecessor_ready(p,active,done)
                                 for p in predecessors):
        return False
    # A rewarded/active successor or active previous reward-chain quest
    # prevents starting a chain out of order.
    next_reward=int(req.get('RewardNextQuest',0))
    if next_reward and next_reward in active|done:
        return False
    if catalog.reward_previous.get(qid,set()) & active:
        return False
    breadcrumb=int(req.get('BreadcrumbForQuestId',0))
    if breadcrumb:
        # Refuse only what we know has moved on. The history packet is bounded,
        # so absence proves nothing; demanding proof of "unrewarded" withheld
        # every lead-in quest whose target the server never reported -- 35
        # enabled ones in the level 8-25 band, including quest 428 at the
        # Sepulcher.
        if breadcrumb in active|done or dict(getattr(state,'quest_completions',())).get(breadcrumb) is True:
            return False
    return not bool(catalog.breadcrumbs.get(qid,set()) & active)


def condition_value(a,state,active,done):
    if (a.get('SourceTypeOrReferenceId')!='19' or a.get('ConditionTarget')!='0'
            or a.get('ScriptName')):
        return None
    kind=int(a['ConditionTypeOrReference'])
    value=int(a['ConditionValue1'])
    history=dict(getattr(state,'quest_completions',()))
    journal={q.quest_id:q for q in getattr(state,'quests',())}
    rewarded=True if value in done else False if value in active else history.get(value)
    if kind==8:
        result=rewarded
    elif kind==9:
        # AzerothCore QUESTTAKEN means INCOMPLETE, not merely in the log.
        result=value in active and value in journal and not journal[value].complete
    elif kind==28:
        result=value in active and value in journal and journal[value].complete and value not in done
    elif kind==14:
        result=False if value in active|done else True if rewarded is False else None
    elif kind in (15,16):
        race,cls=character_tokens(state)
        index=(CLASSES.get(cls) if kind==15 else RACES.get(race))
        result=bool(value & (1<<(index-1))) if index else None
    elif kind==27:
        # AzerothCore ComparisonType: EQ, GT, LT, GE, LE, NE.
        op=int(a.get('ConditionValue2',-1))
        level=state.player.level
        result=(level==value,level>value,level<value,level>=value,level<=value,level!=value)[op] if 0<=op<6 else None
    else:
        return None
    return not result if result is not None and a.get('NegativeCondition')=='1' else result


def conditions_ready(node,state,active,done):
    groups={}
    for cond in node.findall('.//Condition'):
        a=cond.attrib
        groups.setdefault(a.get('ElseGroup','0'),[]).append(
            condition_value(a,state,active,done))
    # OR of AND groups, never invert missing information.
    return not groups or any(all(value is True for value in group) for group in groups.values())
