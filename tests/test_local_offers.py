from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import local_offers
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
from wotlkbuddy.questing.npc_visit import verified_npc_route


def test_partial_npc_path_is_recoverable():
    with pytest.raises(EncounterRouteUnavailable,match='partial path'):
        verified_npc_route([Vec3(0,0,0),Vec3(5,0,0)],
                           Vec3(0,0,0),Vec3(50,0,0))


def test_local_sweep_collects_with_active_quest_and_skips_failed_giver(monkeypatch):
    state=NS(player=NS(guid='player',level=9,dead=False,in_combat=False),
             quests=[NS(quest_id=371)],truncated=False,merchant_open=False,dialog=None)
    where=NS(position=Vec3(0,0,0),map_id=0)
    givers=[NS(name=n,entry=i,distance=d,position=Vec3(d,0,0),source='profile')
            for n,i,d in [('A',1,10),('B',2,20),('C',3,30)]]
    monkeypatch.setattr(local_offers,'nearby_profile_quest_givers',lambda **kw:givers)
    visits=[]
    def visit(**kw):
        visits.append(kw['npc_id'])
        if kw['npc_id']==1:
            raise EncounterRouteUnavailable('partial path')
    monkeypatch.setattr(local_offers,'visit_npc',visit)
    monkeypatch.setattr(local_offers,'accept_npc_offers',lambda **kw:(100+kw['npc_id'],))
    memory={}
    args=dict(profile=None,location=lambda:(state,where),cap=lambda:state,
              driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True),
              nav=None,db=None,pid=1,hud=Mock(),set_native_status=Mock(),log=Mock(),
              memory=memory,now=lambda:100.)
    assert local_offers.collect_profile_offers(**args)=={'B':(102,), 'C':(103,)}
    assert visits==[1,2,3]
    assert local_offers.collect_profile_offers(**args)=={}
    assert visits==[1,2,3]
    state.player.level=10
    assert local_offers.collect_profile_offers(**args)=={'B':(102,), 'C':(103,)}


def test_journal_reserve_prevents_more_local_pickups(monkeypatch):
    state=NS(quests=list(range(23)))
    discovery=Mock()
    monkeypatch.setattr(local_offers,'nearby_profile_quest_givers',discovery)
    assert local_offers.collect_profile_offers(profile=None,location=lambda:(state,None),
        cap=None,driver=None,nav=None,db=None,pid=1,hud=Mock(),set_native_status=Mock(),
        log=Mock(),memory={})=={}
    discovery.assert_not_called()


def test_empty_offer_has_longer_cooldown():
    from wotlkbuddy.questing.missed_quests import offer_retry_due
    player=NS(guid='p',level=11)
    memory={('p',11,10666):100.,('no_offer','p',11,10666):100.}
    assert not offer_retry_due(memory,player,10666,400.)
    assert offer_retry_due(memory,player,10666,1900.)
    player.level=12
    assert offer_retry_due(memory,player,10666,400.)


def test_active_journal_does_not_trigger_remote_opportunistic_pickup(monkeypatch):
    from wotlkbuddy.questing import missed_quests
    state=NS(player=NS(guid='player',level=5),quests=[NS(quest_id=371)])
    where=NS(position=Vec3(0,0,0),map_id=0)
    candidate=NS(giver=NS(distance=900))
    discovery=Mock(return_value=[candidate])
    plan=Mock(return_value=None)
    monkeypatch.setattr(local_offers,'nearby_profile_quest_givers',lambda **kw:[])
    monkeypatch.setattr(local_offers,'profile_object_givers',lambda **kw:[])
    monkeypatch.setattr(missed_quests,'recovery_offers',discovery)
    monkeypatch.setattr(local_offers,'plan_recovery_offer',plan)
    result=local_offers.collect_profile_offers(profile=None,location=lambda:(state,where),
        cap=None,driver=None,nav=None,db=None,pid=1,hud=Mock(),set_native_status=Mock(),
        log=Mock(),memory={})
    assert result=={}
    # Searched wide, but a giver past 160 yards is kept only for a quest
    # below everything in the journal (none here: levels unknown).
    assert plan.call_args.args[0]==()


def test_a_far_giver_of_a_quest_below_the_journal_is_kept(monkeypatch):
    # Live 20261221-010933: Escorting Erland (11), 1000 yards off, never
    # fetched while the journal held quests of 15 to 22.
    from wotlkbuddy.questing import missed_quests
    state=NS(player=NS(guid='player',level=18),quests=[NS(quest_id=530,level=20),NS(quest_id=1961,level=15)])
    where=NS(position=Vec3(0,0,0),map_id=0)
    erland=NS(giver=NS(distance=1000),level_rank=11)
    harder=NS(giver=NS(distance=900),level_rank=16)
    monkeypatch.setattr(local_offers,'nearby_profile_quest_givers',lambda **kw:[])
    monkeypatch.setattr(local_offers,'profile_object_givers',lambda **kw:[])
    monkeypatch.setattr(missed_quests,'recovery_offers',Mock(return_value=[erland,harder]))
    plan=Mock(return_value=None)
    monkeypatch.setattr(local_offers,'plan_recovery_offer',plan)
    local_offers.collect_profile_offers(profile=None,location=lambda:(state,where),
        cap=None,driver=None,nav=None,db=None,pid=1,hud=Mock(),set_native_status=Mock(),
        log=Mock(),memory={})
    assert plan.call_args.args[0]==(erland,)


def test_active_predecessor_is_a_temporary_discovery_hint():
    from wotlkbuddy.questing.quest_metadata import QuestMetadata, active_predecessor_pending
    rule = QuestMetadata(3902, 2, 3, 0, 690, 0, 376, 0, 2)
    assert active_predecessor_pending(rule, {376}, set())
    assert not active_predecessor_pending(rule, set(), {376})
    assert not active_predecessor_pending(rule, set(), set())


def test_empty_offer_shared_cooldown_between_objective_and_offer_phases(monkeypatch):
    state=NS(player=NS(guid='p',level=3), quests=[], truncated=False)
    where=NS(position=Vec3(0,0,0),map_id=0)
    giver=NS(name='Saltain',entry=1740,distance=10,position=Vec3(10,0,0),source='profile')
    monkeypatch.setattr(local_offers,'nearby_profile_quest_givers',lambda **kw:[giver])
    monkeypatch.setattr(local_offers,'profile_object_givers',lambda **kw:[])
    visit=Mock(return_value=None)
    monkeypatch.setattr(local_offers,'visit_npc',visit)
    monkeypatch.setattr(local_offers,'accept_npc_offers',lambda **kw:())
    from wotlkbuddy.questing import missed_quests
    monkeypatch.setattr(missed_quests,'recovery_offers',lambda *a,**kw:())
    monkeypatch.setattr(local_offers,'plan_recovery_offer',lambda *a,**kw:None)
    memory={}
    args=dict(profile=None,location=lambda:(state,where),cap=lambda:state,driver=NS(),
              nav=None,db=None,pid=1,hud=Mock(),set_native_status=Mock(),log=Mock(),now=lambda:100.)
    assert local_offers.collect_profile_offers(**args,memory=memory)=={'Saltain':()}
    assert local_offers.collect_profile_offers(**args,recovery_memory=memory)=={}
    visit.assert_called_once()


def test_a_finished_quest_does_not_count_as_journal_work_for_far_givers():
    state=NS(quests=[NS(quest_id=1358,level=15,complete=True),NS(quest_id=516,level=21,complete=False)])
    clarice=NS(giver=NS(distance=1500),level_rank=15)
    work=NS(steps=[NS(kind='objective',quest_id=1358),NS(kind='objective',quest_id=516)])
    assert local_offers.worth_the_walk([clarice],state,160,work)==(clarice,)
    state.quests.append(NS(quest_id=435,level=11,complete=False))
    assert local_offers.worth_the_walk([clarice],state,160,work)==(clarice,)       # no known way to do that one
    assert local_offers.worth_the_walk([clarice],state,160,work,True)==()          # in the middle of another
    far=NS(**{**vars(clarice),'giver':NS(distance=9000.)})
    assert local_offers.worth_the_walk([far],state,160,work)==()                   # not across the world for it
    work.steps.append(NS(kind='objective',quest_id=435))
    assert local_offers.worth_the_walk([clarice],state,160,work)==()
