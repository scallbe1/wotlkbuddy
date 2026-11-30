from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde.profile import HordeProfile
from wotlkbuddy.horde.realm_quest_catalog import RealmQuestCatalog
from wotlkbuddy.horde import realm_profile


def sample_catalog():
    node=ET.fromstring('<Quest id="99" title="Delivery" minLevel="1" level="2" maxLevel="0" raceMask="0" classMask="0" questType="2" disabled="false"><Requirements PrevQuestID="0" ExclusiveGroup="0" NextQuestID="0"/><LogDescription>Speak to Receiver.</LogDescription><Giver kind="creature" entry="10" name="Giver"/><Receiver kind="creature" entry="11" name="Receiver"/><Objectives><Objective type="no_numeric_objective"/></Objectives></Quest>')
    return RealmQuestCatalog({99:node},'test')


def test_catalog_only_delivery_is_added_and_level_gate_enforced(monkeypatch):
    catalog=sample_catalog()
    monkeypatch.setattr(realm_profile,'metadata_for',lambda db:catalog)
    profile=HordeProfile('zone','test.xml',(),(),(),.2,2,())
    state=NS(truncated=False,player=NS(level=2),resources=NS(race_token='Scourge',class_token='MAGE'),quests=(),quest_completions=())
    world=NS(map_id=0,position=Vec3(0,0,0))
    db=NS(find=lambda entry,map_id,limit:(NS(position=Vec3(entry,0,0)),))
    extended=realm_profile.augment_profile(profile,state,world,db)
    assert [(s.kind,s.quest_id,s.entry) for s in extended.steps]==[('pickup',99,10),('turnin',99,11)]
    assert realm_profile.eligible_giver_ids(extended,state,db,NS(entry=10,role='quest'),0)==frozenset({99})
    state.player.level=0
    assert realm_profile.augment_profile(profile,state,world,db)==profile
    assert not realm_profile.eligible_giver_ids(extended,state,db,NS(entry=10,role='quest'),0)
