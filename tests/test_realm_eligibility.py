from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

from wotlkbuddy.questing.realm_quest_catalog import RealmQuestCatalog
from wotlkbuddy.questing.realm_eligibility import condition_value


def test_reverse_nextquest_requires_rewarded_predecessor():
    records={}
    for qid,next_id in [(1,2),(2,0)]:
        records[qid]=ET.fromstring(f'<Quest id="{qid}" minLevel="1" level="1" maxLevel="0" raceMask="0" classMask="0" questType="2" disabled="false"><Requirements PrevQuestID="0" NextQuestID="{next_id}" ExclusiveGroup="0"/></Quest>')
    catalog=RealmQuestCatalog(records,'test')
    state=NS(player=NS(level=6),resources=NS(race_token='Scourge',class_token='MAGE'),quests=(),quest_completions=())
    assert not catalog.discovery_eligible(catalog[2],state,set(),set())
    assert not catalog.discovery_eligible(catalog[2],state,{1},set())
    assert catalog.discovery_eligible(catalog[2],state,set(),{1})


def test_conditions_distinguish_active_complete_rewarded_and_unknown():
    state=NS(player=NS(level=6),resources=NS(race_token='Scourge',class_token='MAGE'),
             quests=(NS(quest_id=1,complete=True),),quest_completions=())
    a=dict(SourceTypeOrReferenceId='19',ConditionTarget='0',ConditionValue1='1',
           ConditionTypeOrReference='9',NegativeCondition='0')
    assert condition_value(a,state,{1},set()) is False
    a['ConditionTypeOrReference']='28'
    assert condition_value(a,state,{1},set()) is True
    a.update(ConditionTypeOrReference='8',ConditionValue1='2',NegativeCondition='1')
    assert condition_value(a,state,{1},set()) is None


def test_a_lead_in_quest_survives_an_unknown_history_packet():
    # Realm shape of quest 428 (Lost Deathstalkers, High Executor Hadrec at the
    # Sepulcher), which is a breadcrumb for 429. The history packet is bounded:
    # a target it never mentioned is unknown, not completed, and the NPC has
    # the last word on acceptance.
    records={}
    for qid,breadcrumb in [(428,429),(429,0)]:
        records[qid]=ET.fromstring(
            f'<Quest id="{qid}" minLevel="10" level="12" maxLevel="0" raceMask="0"'
            f' classMask="0" questType="2" disabled="false"><Requirements'
            f' PrevQuestID="0" NextQuestID="0" ExclusiveGroup="0"'
            f' BreadcrumbForQuestId="{breadcrumb}"/></Quest>')
    catalog=RealmQuestCatalog(records,'test')
    state=NS(player=NS(level=16),resources=NS(race_token='Human',class_token='MAGE'),
             quests=(),quest_completions=())
    assert catalog.discovery_eligible(catalog[428],state,set(),set())
    # What the packet does say still refuses it.
    assert not catalog.discovery_eligible(catalog[428],state,{429},set())
    assert not catalog.discovery_eligible(catalog[428],state,set(),{429})
    reported=NS(player=state.player,resources=state.resources,quests=(),
                quest_completions=((429,True),))
    assert not catalog.discovery_eligible(catalog[428],reported,set(),set())
