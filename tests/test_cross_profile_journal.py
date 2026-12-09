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
