from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.profile import QuestingProfile
from wotlkbuddy.questing.realm_quest_catalog import RealmQuestCatalog
from wotlkbuddy.questing import realm_profile


def sample_catalog():
    node=ET.fromstring('<Quest id="99" title="Delivery" minLevel="1" level="2" maxLevel="0" raceMask="0" classMask="0" questType="2" disabled="false"><Requirements PrevQuestID="0" ExclusiveGroup="0" NextQuestID="0"/><LogDescription>Speak to Receiver.</LogDescription><Giver kind="creature" entry="10" name="Giver"/><Receiver kind="creature" entry="11" name="Receiver"/><Objectives><Objective type="no_numeric_objective"/></Objectives></Quest>')
    return RealmQuestCatalog({99:node},'test')


def test_catalog_only_delivery_is_added_and_level_gate_enforced(monkeypatch):
    catalog=sample_catalog()
    monkeypatch.setattr(realm_profile,'metadata_for',lambda db:catalog)
    profile=QuestingProfile('zone','test.xml',(),(),(),.2,2,())
    state=NS(truncated=False,player=NS(level=2),resources=NS(race_token='Scourge',class_token='MAGE'),quests=(),quest_completions=())
    world=NS(map_id=0,position=Vec3(0,0,0))
    db=NS(find=lambda entry,map_id,limit:(NS(position=Vec3(entry,0,0)),))
    extended=realm_profile.augment_profile(profile,state,world,db)
    assert [(s.kind,s.quest_id,s.entry) for s in extended.steps]==[('pickup',99,10),('turnin',99,11)]
    assert realm_profile.eligible_giver_ids(extended,state,db,NS(entry=10,role='quest'),0)==frozenset({99})
    state.player.level=0
    assert realm_profile.augment_profile(profile,state,world,db)==profile
    assert not realm_profile.eligible_giver_ids(extended,state,db,NS(entry=10,role='quest'),0)


def test_eligible_above_recommended_level_with_distant_objectives(monkeypatch):
    node=ET.fromstring(
        '<Quest id="99" title="Crypt test" minLevel="7" level="13" maxLevel="0" '
        'raceMask="0" classMask="0" questType="2" disabled="false">'
        '<Requirements PrevQuestID="98" ExclusiveGroup="0" NextQuestID="0"/>'
        '<LogDescription>Kill 8 Wolf and 8 Bear and bring the Skull.</LogDescription>'
        '<Giver kind="creature" entry="10" name="Giver"/>'
        '<Receiver kind="creature" entry="10" name="Giver"/>'
        '<Objectives><Objective type="creature_credit" entry="20" count="8" name="Wolf"/>'
        '<Objective type="creature_credit" entry="21" count="8" name="Bear"/>'
        '<Objective type="collect_item" entry="30" count="1" name="Skull">'
        '<QuestItemAssociation kind="creature" entry="22" name="Chief"/>'
        '</Objective></Objectives></Quest>')
    catalog=RealmQuestCatalog({99:node},'test')
    monkeypatch.setattr(realm_profile,'metadata_for',lambda db:catalog)
    profile=QuestingProfile('zone','test.xml',(),(),(),.2,2,())
    state=NS(truncated=False,player=NS(level=12),
        resources=NS(race_token='Scourge',class_token='MAGE'),quests=(),
        quest_completions=((98,True),))
    world=NS(map_id=0,position=Vec3(0,0,0))
    positions={10:Vec3(10,0,0),20:Vec3(1000,0,0),
               21:Vec3(1010,0,0),22:Vec3(1020,0,0)}
    db=NS(find=lambda entry,map_id,limit:(NS(position=positions[entry]),))
    extended=realm_profile.augment_profile(profile,state,world,db)
    assert [s.kind for s in extended.steps]==['pickup','objective','objective','objective','turnin']
    assert [o.kind for o in extended.quests[0].objectives]==['KillMob','KillMob','CollectItem']
    assert extended.quests[0].objectives[0].hotspots==(positions[20],)
    assert realm_profile.eligible_giver_ids(extended,state,db,NS(entry=10,role='quest'),0)==frozenset({99})
    # A rewarded prerequisite is still mandatory.
    state.quest_completions=((98,False),)
    assert realm_profile.augment_profile(profile,state,world,db)==profile
    state.quest_completions=((98,True),)
    state.player.level=6
    assert realm_profile.augment_profile(profile,state,world,db)==profile
    # Once accepted, the original receiver is still known from the camp.
    state.player.level=12
    state.quests=(NS(quest_id=99,complete=False,objectives=(
        NS(kind='monster',description='Wolf slain: 0/8'),
        NS(kind='monster',description='Bear slain: 0/8'),
        NS(kind='item',description='Skull: 0/1'))),)
    world.position=positions[20]
    active=realm_profile.augment_profile(profile,state,world,db)
    assert [s.kind for s in active.steps]==['objective','objective','objective','turnin']
    assert active.steps[-1].world_position==positions[10]


def test_gameobject_receiver_is_not_scheduled_as_same_numbered_npc(monkeypatch):
    from dataclasses import replace
    from wotlkbuddy.questing.profile import OrderStep
    catalog=sample_catalog()
    catalog.records[99].find('Receiver').set('kind','gameobject')
    monkeypatch.setattr(realm_profile,'metadata_for',lambda db:catalog)
    step=OrderStep('turnin',99,'Delivery',11,npc_name='Crate',
                   world_position=Vec3(11,0,0))
    profile=QuestingProfile('zone','test.xml',(),(),(step,),.2,2,())
    logs=[]
    result=realm_profile.classify_profile_receivers(profile,NS(),active_ids={99},log=logs.append)
    assert result.steps[0].giver_type=='object'
    # A realm-confirmed object relation with coordinates is a real turn-in now:
    # it is never handed to the NPC executor, and it is no longer parked.
    assert result.steps[0].supported
    assert not logs
    monkeypatch.setenv('WOTLKBUDDY_OBJECT_REWARDS','0')
    deferred=realm_profile.classify_profile_receivers(profile,NS(),active_ids={99},
                                                      log=logs.append)
    assert not deferred.steps[0].supported
    assert 'gameobject receiver' in logs[0]
    monkeypatch.delenv('WOTLKBUDDY_OBJECT_REWARDS')
    catalog.records[99].find('Receiver').set('kind','creature')
    assert realm_profile.classify_profile_receivers(profile,NS()).steps==(step,)
    explicit=replace(profile,steps=(replace(step,giver_type='object'),))
    assert not realm_profile.classify_profile_receivers(
        explicit,NS(),active_ids=set()).steps[0].supported


def test_dungeon_and_raid_quests_are_never_offered(monkeypatch):
    """User rule: no quest that needs a dungeon. Arugal Must Die (QuestInfoID
    81) was skipped only by accident before."""
    def quest(info):
        return ET.fromstring(
            '<Quest id="99" title="Arugal Must Die" minLevel="1" level="2" maxLevel="0" raceMask="0" '
            'classMask="0" questType="2" disabled="false"><Requirements PrevQuestID="0" ExclusiveGroup="0" '
            f'NextQuestID="0" QuestInfoID="{info}"/><LogDescription>Speak to Receiver.</LogDescription>'
            '<Giver kind="creature" entry="10" name="Giver"/><Receiver kind="creature" entry="11" name="Receiver"/>'
            '<Objectives><Objective type="no_numeric_objective"/></Objectives></Quest>')
    profile=QuestingProfile('zone','test.xml',(),(),(),.2,2,())
    state=NS(truncated=False,player=NS(level=2),resources=NS(race_token='Scourge',class_token='MAGE'),quests=(),quest_completions=())
    world=NS(map_id=0,position=Vec3(0,0,0))
    db=NS(find=lambda entry,map_id,limit:(NS(position=Vec3(entry,0,0)),))
    for info in (81,62,85):
        monkeypatch.setattr(realm_profile,'metadata_for',lambda db,c=RealmQuestCatalog({99:quest(info)},'test'):c)
        assert realm_profile.augment_profile(profile,state,world,db)==profile
    monkeypatch.setattr(realm_profile,'metadata_for',lambda db:RealmQuestCatalog({99:quest(0)},'test'))
    assert realm_profile.augment_profile(profile,state,world,db)!=profile


def test_an_offered_quest_is_accepted_before_its_objectives_can_be_planned(monkeypatch):
    """Live: Anastasia offered the Mage quest 'Investigate the Alchemist Shop'
    after a turn-in; with no objective plan the bot walked away."""
    from wotlkbuddy.questing import realm_execution
    node=ET.fromstring(
        '<Quest id="1960" title="Investigate the Alchemist Shop" minLevel="15" level="16" maxLevel="0" '
        'raceMask="0" classMask="0" questType="2" disabled="false"><Requirements PrevQuestID="0" '
        'ExclusiveGroup="0" NextQuestID="0"/><LogDescription>Bring the item.</LogDescription>'
        '<Giver kind="creature" entry="4568" name="Anastasia Hartwell"/>'
        '<Receiver kind="creature" entry="4568" name="Anastasia Hartwell"/>'
        '<Objectives><Objective type="collect_item" entry="7247" count="1" name="Chest"/></Objectives></Quest>')
    monkeypatch.setattr(realm_profile,'metadata_for',lambda db:RealmQuestCatalog({1960:node},'test'))
    monkeypatch.setattr(realm_execution,'compile_objectives',lambda *a:None)
    profile=QuestingProfile('zone','test.xml',(),(),(),.2,2,())
    state=NS(truncated=False,player=NS(level=18),resources=NS(race_token='Scourge',class_token='MAGE'),quests=(),quest_completions=())
    db=NS(find=lambda entry,map_id,limit:(NS(position=Vec3(5,0,0)),))
    logs=[]
    extended=realm_profile.augment_profile(profile,state,NS(map_id=0,position=Vec3(0,0,0)),db,log=logs.append)
    assert [(s.kind,s.quest_id,s.entry) for s in extended.steps]==[('pickup',1960,4568)]
    assert any('accepting quest 1960' in m for m in logs)
    node.set('level','21')   # more than 2 levels above an 18: leave it for later
    assert realm_profile.augment_profile(profile,state,NS(map_id=0,position=Vec3(0,0,0)),db)==profile
