from wotlkbuddy.questing.training_goals import TrainingGoal,save_goal,load_goal
from wotlkbuddy.questing.encounter import Enemy,assess_encounter
from wotlkbuddy.game.types import Vec3
from types import SimpleNamespace

def test_training_goal_persists_and_retries_only_when_useful(tmp_path):
    g=TrainingGoal(6,50,8,(('Frostbolt','Rank 1',95),),'Isabella',2124,0,(1846,1634,97),1.)
    save_goal('guid','Aarr',g,tmp_path)
    restored=load_goal('guid','Aarr',tmp_path)
    assert restored==g
    assert not restored.due(6,50,8)
    assert restored.due(6,95,8)
    assert restored.due(6,50,6)
    assert restored.due(7,50,8)
    assert load_goal('guid2','Aarr',tmp_path) is None

def test_level6_vs_5_3_3_pack_is_more_than_he_takes_at_once():
    # One rule (fight_verdict): three are one fight only when clearly weaker
    # on average, or two of them gray. Level 3s are not gray to level 6.
    p=SimpleNamespace(level=6,health=110,max_health=110)
    r=SimpleNamespace(mana=100,max_mana=100)
    a=Enemy('a',1667,'Meven Korgal',Vec3(17,0,0),5,'normal',102)
    b=Enemy('b',1506,'Convert',Vec3(22,0,0),3,'normal',71)
    c=Enemy('c',1507,'Initiate',Vec3(11,0,0),3,'normal',81)
    plan=assess_encounter(p,r,Vec3(0,0,0),a,(a,b,c),(1667,))
    assert not plan.allowed and 'more than he takes at once' in plan.reason
    assert assess_encounter(p,r,Vec3(0,0,0),a,(a,b),(1667,)).allowed
    p.health=40
    assert not assess_encounter(p,r,Vec3(0,0,0),a,(a,b),(1667,)).allowed


def test_empty_training_record_does_not_refresh_after_cash_gain():
    g=TrainingGoal(6,61,8,(),'Isabella',2124,0,(1,2,3),1)
    assert not g.due(6,61,8)
    assert not g.due(6,155,8)
    assert not g.due(6,235,5)
    assert g.due(7,235,5)
    assert not TrainingGoal(7,298,4,(),'Cain Firesong',2128,0,(1,2,3),1).due(7,400,4)
