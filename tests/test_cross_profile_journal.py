from types import SimpleNamespace as NS
from unittest.mock import patch
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.profile import QuestingProfile, OrderStep, QuestSpec, ObjectiveSpec
from wotlkbuddy.questing.journal_profiles import supplement_active_journal

def profile(name, qid):
    p=Vec3(10,20,3)
    return QuestingProfile(name,name+'.xml',(QuestSpec(qid,name,(ObjectiveSpec('KillMob',4,1,(),(p,)),)),),
        (), (OrderStep('pickup',qid,entry=5,world_position=p),
             OrderStep('objective',qid,entry=4,objective_type='KillMob'),
             OrderStep('turnin',qid,entry=5,world_position=p)),.2,2,())

def test_active_cross_profile_only_same_map():
    first=profile('current',1)
    second=profile('previous',2)
    state=NS(quests=[NS(quest_id=1,complete=False),NS(quest_id=2,complete=False)])
    db=NS(find=lambda *a:[NS(position=Vec3(10,20,3))])
    with patch('wotlkbuddy.questing.journal_profiles.candidate_profiles',return_value=[second]):
        result=supplement_active_journal(first,state,NS(map_id=0),db,'.',lambda _:None)
    assert {q.quest_id for q in result.quests}=={1,2}
    assert [s.kind for s in result.steps if s.quest_id==2]==['objective','turnin']
    assert result.vendors==first.vendors
    assert result.zone_anchor_hint==(10,20)

def test_no_same_map_anchor_retains_gap():
    first=profile('current',1)
    second=profile('previous',2)
    state=NS(quests=[NS(quest_id=2,complete=False)])
    with patch('wotlkbuddy.questing.journal_profiles.candidate_profiles',return_value=[second]):
        result=supplement_active_journal(first,state,NS(map_id=0),NS(find=lambda *a:[]),'.',lambda _:None)
    assert result==first


def test_a_delivery_only_quest_comes_with_its_hand_in_from_another_profile():
    # Live 20261220-213718: 'Border Crossings' (477) is handed in at a Dalaran
    # Crate; the client never marks it complete and it has no objective
    # steps, so it stayed 'no verified executable same-map source' all run.
    p=Vec3(10,20,3)
    first=profile('current',1)
    source=QuestingProfile('silverpine','silverpine.xml',(),(),
        (OrderStep('pickup',477,entry=2121,world_position=p,npc_name='Shadow Priest Allister',
                   name='Border Crossings'),
         OrderStep('turnin',477,entry=1627,world_position=p,npc_name='Dalaran Crate',
                   name='Border Crossings',giver_type='object')),.2,2,())
    border=NS(quest_id=477,complete=False,objectives=(),title='Border Crossings')
    db=NS(find=lambda *a:[NS(position=Vec3(10,20,3))])
    with patch('wotlkbuddy.questing.journal_profiles.candidate_profiles',return_value=[source]):
        result=supplement_active_journal(first,NS(quests=[border]),NS(map_id=0),db,'.',lambda _:None)
    assert [s.kind for s in result.steps if s.quest_id==477]==['turnin']
    from wotlkbuddy.questing.objective_diagnostics import active_journal_coverage
    rows=active_journal_coverage(result,NS(quests=[border]))
    assert rows[0]['status']=='ready_to_turn_in'


def test_a_hand_in_on_the_other_continent_waits_until_he_is_there():
    # Live 20270102-004400: 'Report to Anastasia', taken in Sen'jin, handed in in the Undercity.
    here,there=Vec3(-839,-4939,21),Vec3(1813,56,-47)
    source=QuestingProfile('mage','mage.xml',(),(),
        (OrderStep('pickup',1959,entry=5880,world_position=here,npc_name="Un'Thuwa"),
         OrderStep('turnin',1959,entry=4568,world_position=there,npc_name='Anastasia Hartwell')),.2,2,())
    quest=NS(quest_id=1959,complete=True,objectives=(),title='Report to Anastasia')
    stands={(5880,1):here,(4568,0):there}
    db=NS(find=lambda entry,map_id,n:[NS(position=stands[entry,map_id])] if (entry,map_id) in stands else [])
    def steps(map_id):
        said=[]
        with patch('wotlkbuddy.questing.journal_profiles.candidate_profiles',return_value=[source]):
            result=supplement_active_journal(profile('current',1),NS(quests=[quest]),NS(map_id=map_id),db,'.',said.append)
        return [s.kind for s in result.steps if s.quest_id==1959],said
    found,said=steps(1)
    from wotlkbuddy.questing.journal_profiles import hand_ins_there
    assert not found and 'other continent' in said[0] and hand_ins_there(NS(quests=[quest]))=={0:{1959}}
    assert steps(0)[0]==['turnin'] and not hand_ins_there(NS(quests=[quest]))


def test_the_receivers_own_camp_does_not_make_the_road_unsafe():
    # Live 20261220-213718: three level 14 Dalaran Apprentices at the Dalaran
    # Crate (Border Crossings) made the road from the Sepulcher 'unsafe' for
    # a level 17. Their level still counts: a level 12 is kept off that road.
    from wotlkbuddy.questing.quest_batching import safe_road
    crate = Vec3(-22.5, 1354.5, 59.65)
    sepulcher = NS(position=Vec3(510, 1600, 127), map_id=0)
    assert safe_road(NS(player=NS(level=17), resources=NS(race_token='Scourge')), sepulcher, crate)
    assert not safe_road(NS(player=NS(level=12), resources=NS(race_token='Scourge')), sepulcher, crate)
