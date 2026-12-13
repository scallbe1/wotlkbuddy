from dataclasses import replace
from types import SimpleNamespace as NS
from argparse import Namespace
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.quest_priority import quest_ranker
from wotlkbuddy.questing.session_objectives import select_objective
from test_active_objectives_v025 import active,profile
from test_postquest_v021 import snap


def test_lower_level_later_kill_quest_beats_earlier_one():
    state=snap(quests=(replace(active(3901,'Rattling the Rattlecages'),level=10),
                       replace(active(5003,'Later kill quest'),level=4)))
    mode,chosen,_,_=select_objective(Namespace(only='all'),profile(),state,
                                      NS(map_id=0,position=Vec3(0,0,0)))
    assert mode=='kill' and chosen.quest_id==5003


def test_lower_level_collect_quest_beats_higher_level_kill():
    state=snap(quests=(replace(active(376,'The Damned','item'),level=4),
                       replace(active(3901,'Rattling the Rattlecages'),level=10)))
    mode,chosen,_,_=select_objective(Namespace(only='all'),profile(),state,
                                      NS(map_id=0,position=Vec3(0,0,0)))
    assert mode=='collect' and chosen.quest_id==376


def test_progress_then_hotspot_then_profile_order_break_level_ties():
    a=active(3901,'Rattling the Rattlecages')
    b=active(5003,'Later kill quest')
    b=replace(b,objectives=(replace(b.objectives[0],description='7/8'),))
    base=profile()
    state=snap(quests=(a,b))
    candidates=[NS(quest_id=3901,profile_step=3),NS(quest_id=5003,profile_step=4)]
    where=NS(position=Vec3(0,0,0))
    assert min(candidates,key=quest_ranker(base,state,where)).quest_id==5003
    b=replace(b,objectives=a.objectives)
    state=snap(quests=(a,b))
    specs=list(base.quests)
    for index,distance in ((1,100),(2,10)):
        specs[index]=replace(specs[index],objectives=(replace(specs[index].objectives[0],
            hotspots=(Vec3(distance,0,0),)),))
    assert min(candidates,key=quest_ranker(replace(base,quests=tuple(specs)),state,where)).quest_id==5003
    assert min(candidates,key=quest_ranker(base,state,where)).quest_id==3901


def test_route_failure_temporarily_demotes_lower_level_quest():
    import pytest
    from wotlkbuddy.questing.quest_priority import defer_blocked_quest,rank_with_deferrals
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    a=replace(active(3901,'Rattling the Rattlecages'),level=4)
    b=replace(active(5003,'Later kill quest'),level=10)
    state=snap(quests=(a,b))
    memory={}
    with pytest.raises(EncounterRouteUnavailable):
        with defer_blocked_quest(state,3901,memory,now=lambda:100.):
            raise EncounterRouteUnavailable('blocked terrain')
    candidates=[NS(quest_id=3901,profile_step=3),NS(quest_id=5003,profile_step=4)]
    rank=quest_ranker(profile(),state,NS(position=Vec3(0,0,0)))
    assert min(candidates,key=rank_with_deferrals(rank,state,memory,now=lambda:101.)).quest_id==5003
    assert min(candidates,key=rank_with_deferrals(rank,state,memory,now=lambda:221.)).quest_id==3901


def test_deferral_is_cleared_by_progress_and_does_not_mask_telemetry_failure():
    import pytest
    from wotlkbuddy.questing.quest_priority import active_deferrals,defer_blocked_quest
    from wotlkbuddy.live.control import LiveControlError
    a=active(3901,'Rattling the Rattlecages')
    state=snap(quests=(a,))
    key=(state.player.guid,3901)
    memory={key:(220.,state.player.level,0.)}
    changed=replace(state,quests=(replace(a,objectives=(replace(a.objectives[0],description='1/8'),)),))
    assert active_deferrals(changed,memory,now=lambda:101.)=={}
    with pytest.raises(LiveControlError,match='focus lost'):
        with defer_blocked_quest(state,3901,memory,now=lambda:100.):
            raise LiveControlError('focus lost')
    assert not memory


def test_capability_deferral_lasts_longer_and_reopens_after_new_verified_spell():
    import pytest
    from wotlkbuddy.questing.encounter_readiness import CapabilityBlockedEncounter
    from wotlkbuddy.questing.quest_priority import active_deferrals,defer_blocked_quest
    q=NS(quest_id=77,complete=False,objectives=())
    state=NS(player=NS(guid='p',level=5),quests=(q,),action_spells=())
    memory={}
    with pytest.raises(CapabilityBlockedEncounter):
        with defer_blocked_quest(state,77,memory,now=lambda:100.):
            raise CapabilityBlockedEncounter('rejected encounter')
    assert active_deferrals(state,memory,now=lambda:300.)=={77:700.}
    state.action_spells=(NS(name='New ability',spell_id=42,key='3'),)
    assert active_deferrals(state,memory,now=lambda:301.)=={}


def test_general_deferral_wakes_on_restored_resources_but_not_unrelated_kills():
    import pytest
    from wotlkbuddy.questing.quest_priority import active_deferrals,defer_blocked_quest
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    state=NS(player=NS(guid='p',level=10,health=90,max_health=177),
        resources=NS(mana=150,max_mana=486),quests=(NS(quest_id=77,complete=False,objectives=()),),
        action_spells=(),recent_kills=())
    memory={}
    with pytest.raises(EncounterRouteUnavailable):
        with defer_blocked_quest(state,77,memory,now=lambda:100.):
            raise EncounterRouteUnavailable('resource-gated corridor pack')
    # Low resources mean 'drink, then retry': no cooldown is recorded at all.
    assert memory=={}
    assert active_deferrals(state,memory,now=lambda:101.)=={}


def test_capability_deferral_wakes_on_exact_blocker_death_or_movement():
    import pytest
    from wotlkbuddy.questing.encounter_readiness import CapabilityBlockedEncounter
    from wotlkbuddy.questing.quest_priority import active_deferrals,defer_blocked_quest
    state=NS(player=NS(guid='p',level=10),quests=(NS(quest_id=77,complete=False,objectives=()),),
        action_spells=(),recent_kills=((1,'escort','old kill'),))
    p=Vec3(10,0,0)
    memory={}
    driver=NS(rejected_encounters={(0,'escort'):(p,400.)},dangerous_hunt_positions=[(p,100.)])
    def defer():
        with pytest.raises(CapabilityBlockedEncounter):
            with defer_blocked_quest(state,77,memory,now=lambda:100.):
                raise CapabilityBlockedEncounter('blocked',blockers=((0,'escort',p),))
    defer()
    assert active_deferrals(state,memory,now=lambda:101.,driver=driver,where=NS(map_id=0),rows=[])=={77:700.}
    state.recent_kills=((1,'escort','old kill'),(2,'escort','new kill'))
    assert active_deferrals(state,memory,now=lambda:102.,driver=driver)=={}
    assert not driver.rejected_encounters and not driver.dangerous_hunt_positions
    defer()
    rows=[NS(guid='escort',health=90,position=Vec3(30,0,0))]
    assert active_deferrals(state,memory,now=lambda:103.,where=NS(map_id=0),rows=rows)=={}


def geographic_fixture():
    base=profile()
    specs=list(base.quests)
    for index,distance in ((1,60),(2,2921)):
        specs[index]=replace(specs[index],objectives=(replace(specs[index].objectives[0],
            hotspots=(Vec3(distance,0,0),)),))
    # A nearby pickup must not make the distant unfinished objective local.
    steps=list(base.steps)+[replace(base.steps[0],quest_id=5003,
        world_position=Vec3(5,0,0))]
    base=replace(base,quests=tuple(specs),steps=tuple(steps),zone_anchor_hint=(2921,0))
    a=replace(active(3901,'Nearby Scarlet quest'),level=12)
    b=replace(active(5003,'Distant collection'),level=12)
    a=replace(a,objectives=(replace(a.objectives[0],description='2/8'),))
    b=replace(b,objectives=(replace(b.objectives[0],description='4/8'),))
    state=snap(quests=(a,b))
    return base,state,NS(map_id=0,position=Vec3(0,0,0))


def test_actual_local_objective_beats_remote_progress_and_loaded_profile():
    base,state,where=geographic_fixture()
    _,chosen,_,_=select_objective(Namespace(only='objectives'),base,state,where)
    assert chosen.quest_id==3901
    where.position=Vec3(2921,0,0)
    _,chosen,_,_=select_objective(Namespace(only='objectives'),base,state,where)
    assert chosen.quest_id==5003


def test_short_local_deferral_does_not_trigger_long_trip():
    from wotlkbuddy.questing.quest_priority import remember_quest_deferral,rank_with_deferrals
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    base,state,where=geographic_fixture()
    rank=quest_ranker(base,state,where)
    candidates=[NS(quest_id=3901,profile_step=3),NS(quest_id=5003,profile_step=4)]
    memory={}
    remember_quest_deferral(state,3901,memory,EncounterRouteUnavailable('blocked'),now=lambda:100.)
    assert min(candidates,key=rank_with_deferrals(rank,state,memory,now=lambda:101.)).quest_id==3901
    from wotlkbuddy.questing.elite_evacuation import EliteEvacuation
    remember_quest_deferral(state,3901,memory,EliteEvacuation('elite'),now=lambda:100.)
    # Elite patrols move on: three minutes, not ten. A pause that short is
    # waited out; it is no reason for a 2,900-yard trip to the other quest.
    assert min(candidates,key=rank_with_deferrals(rank,state,memory,now=lambda:279.)).quest_id==3901
    from wotlkbuddy.questing.quest_priority import active_deferrals
    assert active_deferrals(state,memory,now=lambda:281.)=={}


def test_nearby_transient_pull_cooldown_keeps_current_quest():
    from wotlkbuddy.questing.quest_priority import remember_quest_deferral,rank_with_deferrals,active_deferrals
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    base,state,where=geographic_fixture()
    rank=quest_ranker(base,state,where)
    candidates=[NS(quest_id=3901,profile_step=3),NS(quest_id=5003,profile_step=4)]
    memory={}
    remember_quest_deferral(state,3901,memory,
        EncounterRouteUnavailable('independent pull window changed; reobserve'),now=lambda:100.)
    assert active_deferrals(state,memory,now=lambda:101.)=={3901:115.}
    assert min(candidates,key=rank_with_deferrals(rank,state,memory,now=lambda:101.)).quest_id==3901
    assert not active_deferrals(state,memory,now=lambda:115.)


def test_nearby_ordinary_cooldown_stays_local_and_reopens_after_bounded_observation():
    from unittest.mock import Mock
    from time import monotonic
    from wotlkbuddy.questing.quest_priority import remember_quest_deferral
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    from wotlkbuddy.questing.session_objectives import wait_for_deferred_objective
    base,state,where=geographic_fixture()
    memory={}
    args=Namespace(only='objectives',_quest_deferrals=memory,_session_identity={'guid':state.player.guid})
    remember_quest_deferral(state,3901,memory,EncounterRouteUnavailable('blocked terrain'),now=monotonic)
    _,chosen,_,_=select_objective(args,base,state,where)
    # This used to be penalized as a 120s/840y journey.
    assert chosen.quest_id==3901
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    report={}
    pause=Mock()
    assert wait_for_deferred_objective(args,state,chosen,report,Mock(),
        profile=base,current=where,location=lambda:(state,where),driver=driver,sleep=pause)
    assert report['active_objective']['status']=='local_retry'
    assert pause.call_count==10 and not memory
    assert select_objective(args,base,state,where)[1].quest_id==3901


def test_delayed_consumable_deferral_reopens_on_live_resource_recovery():
    from wotlkbuddy.questing.quest_priority import remember_quest_deferral,active_deferrals
    from wotlkbuddy.live.control import SupplyInterrupted
    state=NS(player=NS(guid='p',level=15,health=247,max_health=252),
        resources=NS(mana=634,max_mana=786),quests=(NS(quest_id=408,complete=False,objectives=()),),
        action_spells=(),recent_kills=())
    # Below the readiness floor; previous logs had 634/786, right around it.
    state.resources.mana=600
    memory={}
    remember_quest_deferral(state,408,memory,SupplyInterrupted(
        'Conjured consumable did not leave verified bag after bounded observation'),now=lambda:100.)
    assert active_deferrals(state,memory,now=lambda:101.)=={408:220.}
    state.resources.mana=755
    assert active_deferrals(state,memory,now=lambda:102.)=={}


def test_decision_trace_explains_winner_and_remote_alternative():
    base,state,where=geographic_fixture()
    lines=[]
    _,chosen,_,_=select_objective(Namespace(only='objectives'),base,state,where,
                                 decision_log=lines.append)
    assert chosen.quest_id==3901
    assert any('SELECTED: Quest priority:' in line and '(3901)' in line for line in lines)
    assert any('NOT SELECTED:' in line and '(5003)' in line and
               'deciding factor: travel distance (nearer first)' in line for line in lines)


def test_decision_trace_reflects_death_backoff_and_deferral_keys():
    from wotlkbuddy.questing.quest_decision_trace import QuestDecisionTrace
    from wotlkbuddy.questing.quest_priority import quest_ranker
    base,state,where=geographic_fixture()
    candidates=[NS(quest_id=3901,profile_step=3,title='Near'),
                NS(quest_id=5003,profile_step=4,title='Far')]
    rank=quest_ranker(base,state,where)
    trace=QuestDecisionTrace(lambda c:(c.quest_id==3901,*rank(c)),hazard=True)
    selected=min(candidates,key=trace)
    lines=[]
    trace.emit(base,state,where,selected,lines.append)
    assert selected.quest_id==5003
    assert any('deciding factor: geographic death backoff' in line for line in lines)


def test_paused_lower_quest_keeps_him_out_of_other_regions():
    # Live 20261212-160848: a two-minute pause on A Recipe For Death sent Tras
    # 1,800 yards south to Arugal's Folly, so every retry began at the far end.
    import pytest
    from wotlkbuddy.questing.quest_priority import defer_blocked_quest,rank_with_deferrals
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    recipe=replace(active(3901,'A Recipe For Death'),level=12)
    folly=replace(active(5003,"Arugal's Folly"),level=15)
    state=snap(quests=(recipe,folly))
    memory={}
    with pytest.raises(EncounterRouteUnavailable):
        with defer_blocked_quest(state,3901,memory,now=lambda:100.):
            raise EncounterRouteUnavailable('Distant camp transit blocked')
    candidates=[NS(quest_id=3901,profile_step=3),NS(quest_id=5003,profile_step=4)]
    def placed(recipe_yards,folly_yards):
        specs=list(profile().quests)
        for index,yards in ((1,recipe_yards),(2,folly_yards)):
            specs[index]=replace(specs[index],objectives=(replace(specs[index].objectives[0],
                hotspots=(Vec3(yards,0,0),)),))
        rank=quest_ranker(replace(profile(),quests=tuple(specs)),state,NS(position=Vec3(0,0,0)))
        return min(candidates,key=rank_with_deferrals(rank,state,memory,now=lambda:101.)).quest_id
    assert placed(900,1800)==3901      # wait for the paused quest; no trip south
    assert placed(900,200)==5003       # nearby work may fill the pause
