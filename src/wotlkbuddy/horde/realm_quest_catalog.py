"""Read the locally exported realm XML once, with indexed quest and giver lookup."""
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

from wotlkbuddy.horde.quest_metadata import QuestCatalog, QuestMetadata, character_tokens, CLASSES


class RealmQuestCatalog(QuestCatalog):
    def __init__(self, records, source):
        self.records=records
        self.source=str(source)
        self.givers={}
        super().__init__({qid:metadata(node) for qid,node in records.items()},authoritative=True)
        for qid,node in records.items():
            for giver in node.findall('Giver'):
                key=(giver.attrib['kind'],int(giver.attrib['entry']))
                self.givers.setdefault(key,set()).add(qid)

    def discovery_eligible(self,rule,state,active,done,*,recommended_level=False):
        if rule is None or rule.quest_id in active or rule.quest_id in done:
            return False
        node=self.records[rule.quest_id]
        if node.attrib['disabled']=='true' or not rule.character_eligible(
                state,recommended_level=recommended_level):
            return False
        _,cls=character_tokens(state)
        if rule.classes and (cls not in CLASSES or not rule.classes & (1<<(CLASSES[cls]-1))):
            return False
        # Positive prereqs require rewarded history, never just an active quest.
        # Unknown history is deferred, not treated as completed.
        if rule.previous and not self.predecessor_ready(rule.previous,active,done):
            return False
        if rule.exclusive_group>0 and (self.groups[rule.exclusive_group]-{rule.quest_id}) & (active|done):
            return False
        return other_requirements_ready(node,state,active,done)

    def giver_matches(self,quest_id,kind,entry):
        return quest_id in self.givers.get((kind,entry),())


def other_requirements_ready(node,state,active,done):
    req=node.find('Requirements').attrib
    # Do not make a speculative trip for constraints we cannot yet evaluate.
    # Complex scripted conditions, skill/reputation, and breadcrumb mechanics
    # need explicit telemetry or an evaluator before they authorize discovery.
    if any(int(req.get(field,0)) for field in (
            'RequiredSkillID','RequiredSkillPoints','RequiredMinRepFaction',
            'RequiredMaxRepFaction','RequiredFactionId1','RequiredFactionId2',
            'BreadcrumbForQuestId')):
        return False
    groups={}
    history=dict(getattr(state,'quest_completions',()))
    for cond in node.findall('.//Condition'):
        a=cond.attrib
        result=None
        if (a.get('SourceTypeOrReferenceId')=='19' and a.get('ConditionTarget')=='0'
                and not a.get('ScriptName')):
            qid=int(a['ConditionValue1'])
            if a.get('ConditionTypeOrReference')=='8':
                result=True if qid in done else False if qid in active else history.get(qid)
            elif a.get('ConditionTypeOrReference')=='9':
                result=qid in active
            if result is not None and a.get('NegativeCondition')=='1':
                result=not result
        groups.setdefault(a.get('ElseGroup','0'),[]).append(result)
    return not groups or any(all(value is True for value in group) for group in groups.values())


def metadata(node):
    a=node.attrib
    req=node.find('Requirements').attrib
    return QuestMetadata(int(a['id']),int(a['minLevel']),int(a['level']),int(a['maxLevel']),
        int(a['raceMask']),int(a['classMask']),int(req['PrevQuestID']),
        int(req['ExclusiveGroup']),int(a['questType']),int(req['NextQuestID']))


@lru_cache(maxsize=2)
def read_catalog(path,mtime_ns,size):
    if size>64*1024*1024:
        raise ValueError('Realm quest catalog exceeds bounded size')
    root=ET.parse(path).getroot()
    if root.tag!='QuestCatalog' or root.get('schemaVersion')!='1':
        raise ValueError('Unsupported realm quest catalog schema')
    records={}
    for node in root.findall('Quest'):
        qid=int(node.attrib['id'])
        if qid<=0 or qid in records or node.attrib['disabled'] not in ('true','false'):
            raise ValueError('Invalid or duplicate realm quest record')
        records[qid]=node
    if not records or len(records)!=int(root.attrib['questCount']):
        raise ValueError('Realm quest catalog count mismatch')
    return RealmQuestCatalog(records,path)


def load_realm_catalog(path):
    path=Path(path).resolve()
    stat=path.stat()
    return read_catalog(path,stat.st_mtime_ns,stat.st_size)
