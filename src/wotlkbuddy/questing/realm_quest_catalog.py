"""Read the locally exported realm XML once, with indexed quest and giver lookup."""
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

from wotlkbuddy.questing.quest_metadata import QuestCatalog, QuestMetadata, character_tokens, CLASSES


WORTHLESS_BELOW=8   # the realm pays 40% of a quest's experience at eight levels below him, 10% from ten


class RealmQuestCatalog(QuestCatalog):
    def __init__(self, records, source):
        self.records=records
        self.source=str(source)
        self.givers={}
        self.reward_previous={}
        self.breadcrumbs={}
        super().__init__({qid:metadata(node) for qid,node in records.items()},authoritative=True)
        for qid,node in records.items():
            req=node.find('Requirements').attrib
            reward_next=int(req.get('RewardNextQuest',0))
            breadcrumb=int(req.get('BreadcrumbForQuestId',0))
            if reward_next:
                self.reward_previous.setdefault(reward_next,set()).add(qid)
            if breadcrumb:
                self.breadcrumbs.setdefault(breadcrumb,set()).add(qid)
            for giver in node.findall('Giver'):
                key=(giver.attrib['kind'],int(giver.attrib['entry']))
                self.givers.setdefault(key,set()).add(qid)

    def discovery_eligible(self,rule,state,active,done,*,recommended_level=False):
        if rule is None or rule.quest_id in active or rule.quest_id in done:
            return False
        if 0<rule.level<=state.player.level-WORTHLESS_BELOW:
            return False    # Kalimdor at 25: he would start with the quests of level 9
        node=self.records[rule.quest_id]
        if node.attrib['disabled']=='true' or not rule.character_eligible(
                state,recommended_level=recommended_level):
            return False
        _,cls=character_tokens(state)
        if rule.classes and (cls not in CLASSES or not rule.classes & (1<<(CLASSES[cls]-1))):
            return False
        # Positive prereqs require rewarded history, never just an active quest.
        # Unknown history is deferred, not treated as completed.
        if not self.chain_ready(rule,active,done,state):
            return False
        if rule.exclusive_group>0 and (self.groups[rule.exclusive_group]-{rule.quest_id}) & (active|done):
            return False
        return other_requirements_ready(node,state,active,done)

    def chain_ready(self,rule,active,done,state):
        from wotlkbuddy.questing.realm_eligibility import chain_ready
        return chain_ready(self,rule,active,done,state)

    def giver_matches(self,quest_id,kind,entry):
        return quest_id in self.givers.get((kind,entry),())


# QuestInfo.dbc: 1 Group, 62 Raid, 81 Dungeon, 85 Heroic, 88 Raid (10), 89 Raid (25).
GROUP_CONTENT_INFO=frozenset((1,62,81,85,88,89))


def only_during_an_event(node):
    """Whoever gives it, or takes it, is there only while a world event runs.

    Live 20261228-032016: eleven minutes in Orgrimmar waiting for Kruban Darkblade to walk
    past, the Darkmoon Faire's crier. There was no Faire, and no Kruban.
    """
    from wotlkbuddy.questing.npc_catalog import seasonal_npc_entries
    gone = seasonal_npc_entries()
    ends = [[(e.get('kind'), int(e.get('entry') or 0)) for e in node.findall(tag)] for tag in ('Giver', 'Receiver')]
    return any(end and all(kind == 'creature' and entry in gone for kind, entry in end) for end in ends)


def other_requirements_ready(node,state,active,done):
    from wotlkbuddy.questing.realm_eligibility import conditions_ready
    req=node.find('Requirements').attrib
    # AzerothCore QuestSort enum: seasonal, Darkmoon, war effort, Lunar,
    # invasion, Midsummer, Brewfest, Noblegarden, Pilgrim, Love is in the Air.
    # Static spawns include inactive event NPCs. Without verified event
    # state, do not send the leveling planner to holiday quests.
    if int(req.get('QuestSortID',0)) in (-22,-284,-364,-365,-366,-368,-369,-370,-374,-375,-376):
        return False
    if only_during_an_event(node):
        return False
    # Group, dungeon, raid and heroic quests are never taken: a solo character cannot
    # do them (the user's rule). Arugal Must Die and Deathstalkers in Shadowfang
    # used to be skipped only by accident ('objective plan not verified').
    if int(req.get('QuestInfoID',0)) in GROUP_CONTENT_INFO:
        return False
    if any(int(req.get(field,0)) for field in (
            'RequiredSkillID','RequiredSkillPoints','RequiredMinRepFaction',
            'RequiredMaxRepFaction','RequiredFactionId1','RequiredFactionId2')):
        return False
    return conditions_ready(node,state,active,done)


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
