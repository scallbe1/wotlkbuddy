from types import SimpleNamespace as NS
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.worlddata import Spawn
from wotlkbuddy.questing.realm_objectives import realm_objective_candidates


def test_native_candidate_slots_and_ambiguous_journal_are_not_executable(tmp_path):
    values=[77,0,0,0,0,101,-202,0,0,4,1,0,0,303,0,0,0,0,0,4,0,0,0,0,0]
    (tmp_path/'QuestObjectives.local.tsv').write_text('\t'.join(map(str,values))+'\n')
    (tmp_path/'QuestRelations.local.tsv').write_text('77\tcreature\tender\t88\n')
    db=NS(path=tmp_path/'CreatureSpawns.db',find=lambda entry,mid,limit:
           (Spawn(entry,mid,100,0,0),Spawn(entry,mid,10,0,0)))
    state=NS(quests=(NS(quest_id=77,title='Generic',complete=False,objectives=(
        NS(index=1,kind='monster',description='Enemy: 0/4'),
        NS(index=2,kind='monster',description='Other: 0/4'),
        NS(index=3,kind='object',description='Object: 0/1'),
        NS(index=4,kind='item',description='Item: 0/4'))),))
    result=realm_objective_candidates(db,state,7,Vec3(0,0,0))[0]
    assert not result['executable']
    assert result['enders']==[{'kind':'creature','entry':88}]
    mob,obj,item=result['objectives']
    assert mob['matching_journal_indices']==[1,2]
    assert mob['spawn_search_points'][0]==[10,0,0]
    assert obj['kind']=='gameobject_credit' and obj['entry']==202
    assert item['matching_journal_indices']==[4]


def test_missing_local_export_never_substitutes_upstream(tmp_path):
    assert realm_objective_candidates(NS(path=tmp_path/'CreatureSpawns.db'),NS(quests=()),0)==[]
