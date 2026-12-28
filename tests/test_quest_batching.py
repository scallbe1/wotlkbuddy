from dataclasses import replace
from argparse import Namespace
from types import SimpleNamespace as NS
from pathlib import Path
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.profile import load_questing_profile
from wotlkbuddy.questing.quest_batching import choose_ready_turnin, local_batch_plan
from wotlkbuddy.live.codec import QuestRecord,QuestObjective
from test_postquest_v021 import snap


def fixture():
    root=Path(__file__).resolve().parents[1]
    profile=load_questing_profile(root/'src/wotlkbuddy/profiles/Horde/Starter/Tirisfal-Glades-1-12.xml')
    base=snap()
    family=QuestRecord(354,11,False,'Deaths in the Family',(
        QuestObjective(1,True,'item',"Nissa's Remains: 1/1"),QuestObjective(2,True,'item',"Gregor's Remains: 1/1"),
        QuestObjective(3,False,'item',"Thurman's Remains: 0/1")))
    letter=QuestRecord(361,8,True,'A Letter Undelivered',())
    state=replace(base,player=replace(base.player,level=11),quests=(family,letter))
    current=NS(map_id=0,position=Vec3(2848.48,1018.58,117.90))
    return profile,state,current,Namespace(only='objectives',_continuous_training_check=True)


def test_agamand_mills_finishes_thurman_before_remote_letter():
    profile,state,current,args=fixture()
    logs=[]
    assert choose_ready_turnin(args,profile,state,current,log=logs.append) is None
    mode,objective,*_=local_batch_plan(args,profile,state,current)
    assert mode=='collect' and objective.quest_id==354
    # Item names are not yet resolved: the collection selector proposes
    # the first item for tracking, not an authorized combat target.
    assert objective.item_id==2828
    from wotlkbuddy.questing.quest_batching import objective_distance
    assert objective_distance(profile,objective,current,state)<40
    # Name binding for completed items is still handled by the executor.
    # The planner must not infer item identity from journal row ordering.
    assert 'Geographic quest batch' in logs[0]


def test_no_batch_when_local_quest_deferred_or_journal_near_capacity():
    from time import monotonic
    from wotlkbuddy.questing.quest_priority import quest_progress
    profile,state,current,args=fixture()
    args._quest_deferrals={(state.player.guid,354):(monotonic()+120,11,quest_progress(state.quests[0]))}
    assert choose_ready_turnin(args,profile,state,current,log=lambda _:None).quest_id==361
    args._quest_deferrals={}
    state=replace(state,resources=replace(state.resources,free_bag_slots=2))
    assert choose_ready_turnin(args,profile,state,current,log=lambda _:None).quest_id==361


def test_explicit_turnin_mode_is_not_deferred_and_nearby_receiver_wins():
    profile,state,current,args=fixture()
    args.only='turnin'
    assert choose_ready_turnin(args,profile,state,current,log=lambda _:None).quest_id==361
    args.only='objectives'
    current.position=Vec3(2252.83,250.671,34.3437)
    assert choose_ready_turnin(args,profile,state,current,log=lambda _:None).quest_id==361


def test_completed_local_batch_report_continues_without_offer_phase():
    from test_session_controller import session
    s=session()
    assert not s.handle_objectives({'active_objective':{'status':'complete'},
        'deferred_turnin':{'quest_id':354,'next_local_quest_id':362}},1)
    assert s.reason=='cycle_limit' and s.steps[-1]['action']=='deferred_turnin'


def test_progressing_delivery_yield_retains_receiver_and_bypasses_local_batch():
    import pytest
    from wotlkbuddy.questing.quest_batching import deliver_with_deferral
    from wotlkbuddy.questing.return_turnin import DeliverySliceExpired
    profile,state,current,args=fixture()
    state=replace(state,player=replace(state.player,dead=False,in_combat=False))
    args._delivery_deferrals={}
    args._delivery_resume={}
    logs=[]
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    kwargs=dict(profile=profile,quest_id=361,capture=lambda:state,
                driver=driver,log=logs.append)
    assert choose_ready_turnin(args,profile,state,current,log=logs.append) is None
    def yielded(**kw):
        raise DeliverySliceExpired('verified progress')
    with pytest.raises(DeliverySliceExpired):
        deliver_with_deferral(args,yielded,**kwargs)
    assert args._delivery_deferrals=={}
    assert args._delivery_resume=={state.player.guid:361}
    assert choose_ready_turnin(args,profile,state,current,log=logs.append).quest_id==361
    result=object()
    assert deliver_with_deferral(args,lambda **kw:result,**kwargs) is result
    assert args._delivery_resume=={}


def test_genuine_delivery_obstruction_clears_resume_without_a_pause():
    import pytest
    from wotlkbuddy.questing.quest_batching import deliver_with_deferral
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    profile,state,current,args=fixture()
    state=replace(state,player=replace(state.player,dead=False,in_combat=False))
    args._delivery_deferrals={}
    args._delivery_resume={state.player.guid:361}
    driver=NS(emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    def blocked(**kw):
        raise EncounterRouteUnavailable('no safe route')
    with pytest.raises(EncounterRouteUnavailable):
        deliver_with_deferral(args,blocked,profile=profile,quest_id=361,
            capture=lambda:state,driver=driver,log=lambda _:None)
    assert args._delivery_resume=={}
    assert not args._delivery_deferrals


def test_resume_pin_cleared_when_receiver_no_longer_eligible():
    profile,state,current,args=fixture()
    args._delivery_deferrals={}
    args._delivery_resume={state.player.guid:361}
    state=replace(state,quests=(state.quests[0],))
    assert choose_ready_turnin(args,profile,state,current,log=lambda _:None) is None
    assert args._delivery_resume=={}


def test_a_finished_collect_item_no_longer_sets_the_quest_distance():
    """Live 20261212-042019: A Recipe For Death's finished bear hearts (85y)
    outranked Ivar the Foul's cleared house; the spiders were 650y away."""
    from wotlkbuddy.questing.quest_batching import objective_distance
    from wotlkbuddy.questing.hunt_objective_state import COMPLETED_COLLECT_ITEMS
    profile,state,current,args=fixture()
    _,objective,*_=local_batch_plan(args,profile,state,current)
    before=objective_distance(profile,objective,current,state)
    COMPLETED_COLLECT_ITEMS.add((354,2830))  # the nearest item, 37y away
    try:
        after=objective_distance(profile,objective,current,state)
    finally:
        COMPLETED_COLLECT_ITEMS.clear()
    assert after!=before and after>before


def test_lower_level_work_comes_before_a_higher_hand_in_however_far():
    # Live 20261213: Tras walked to Tarren Mill for a level 20 hand-in with
    # level 12-16 quests still in his log.
    profile,state,current,args=fixture()
    letter=replace(state.quests[1],level=20)
    state=replace(state,quests=(state.quests[0],letter))
    logs=[]
    assert choose_ready_turnin(args,profile,state,current,log=logs.append) is None
    assert any('Lowest level first' in line and 'Deaths in the Family' in line for line in logs)


def test_current_goal_is_shown_in_game():
    from wotlkbuddy.questing.goal_commitment import remember_goal
    profile,state,current,args=fixture()
    shown=[]
    args._goal_memory={}
    args._set_native_status=lambda phase,quest_id:shown.append((phase,quest_id))
    remember_goal(args,state,354,'summon')
    remember_goal(args,state,361,'hand-in')
    assert shown==[('hunt',354),('turnin',361)]


def test_why_a_lower_quest_is_not_done_first_is_logged():
    from wotlkbuddy.questing.quest_batching import explain_lower_quests
    profile,state,current,args=fixture()
    other=QuestRecord(9999,5,False,'Unknown Errand',(QuestObjective(1,False,'item','Thing: 0/1'),))
    letter=replace(state.quests[1],level=20)
    state=replace(state,quests=(other,letter))
    logs=[]
    explain_lower_quests(args,profile,state,current,letter,logs.append)
    explain_lower_quests(args,profile,state,current,letter,logs.append)
    assert logs==["Lowest level first: 'Unknown Errand' (level 5) is not being done before "
                  "'A Letter Undelivered': no objective steps in the loaded profiles"]


def test_a_lower_quest_further_down_the_list_still_holds_the_hand_in(monkeypatch):
    # Live 20261213-165915: only the top choice was checked; when it did not
    # qualify, The Dead Fields (14) was never looked at and Tras swam toward
    # Tarren Mill for a level 20 hand-in.
    import wotlkbuddy.questing.quest_batching as batching
    from math import inf
    profile,state,current,args=fixture()
    real=batching.objective_distance
    monkeypatch.setattr(batching,'objective_distance',
        lambda p,c,cur,st:inf if c.quest_id==354 else real(p,c,cur,st))
    family=replace(state.quests[0],level=9)
    rats=QuestRecord(364,10,False,'The Mindless Ones',(
        QuestObjective(1,False,'monster','Mindless Zombie slain: 0/8'),
        QuestObjective(2,False,'monster','Wretched Zombie slain: 0/8')))
    letter=replace(state.quests[1],level=20)
    state=replace(state,quests=(family,rats,letter))
    logs=[]
    assert choose_ready_turnin(args,profile,state,current,log=logs.append) is None
    assert any("Lowest level first: 'The Mindless Ones'" in line for line in logs)
    assert args._lower_first==364


def test_the_held_back_quest_is_worked_next():
    from wotlkbuddy.questing.session_objectives import select_objective
    profile,state,current,args=fixture()
    rats=QuestRecord(364,10,False,'The Mindless Ones',(
        QuestObjective(1,False,'monster','Mindless Zombie slain: 0/8'),
        QuestObjective(2,False,'monster','Wretched Zombie slain: 0/8')))
    state=replace(state,quests=(state.quests[0],rats))
    assert select_objective(args,profile,state,current)[1].quest_id==354
    args._lower_first=364
    assert select_objective(args,profile,state,current)[1].quest_id==364


def test_an_enter_the_area_row_the_profile_does_not_list_is_not_a_mismatch():
    # Live 20261213: The Dead Fields shows 'Enter the Dead Fields' (event)
    # above 'Essence of Nightlash: 0/1'; the profile lists only the item, so
    # the quest looked unworkable and he left for Tarren Mill.
    from wotlkbuddy.questing.session_objectives import select_objective
    profile,state,current,args=fixture()
    family=state.quests[0]
    family=replace(family,objectives=(QuestObjective(0,False,'event','Enter the Mills'),)+family.objectives)
    state=replace(state,quests=(family,))
    assert select_objective(args,profile,state,current)[1].quest_id==354


def test_a_profile_counts_its_delivery_quests_for_journal_loyalty():
    # Live 20261213-212047: the Silverpine profile's delivery quests (no
    # <Quest> definition) were not counted, so the Mage class quests won the
    # tie and the ferry hand-in nearby was dropped for Tarren Mill.
    from wotlkbuddy.questing.profile import _profile_quest_ids
    root=Path(__file__).resolve().parents[1]
    assert 361 in _profile_quest_ids(root/'src/wotlkbuddy/profiles/Horde/Starter/Tirisfal-Glades-1-12.xml')


def test_work_here_comes_before_a_hand_in_for_the_next_region_whatever_its_level():
    # The operator: Beren's Peril (21) before Hillsbrad's level 20 hand-in;
    # travel to a higher-level region is low priority.
    profile,state,current,args=fixture()
    family=replace(state.quests[0],level=14)
    letter=replace(state.quests[1],level=12)
    state=replace(state,quests=(family,letter))
    logs=[]
    assert choose_ready_turnin(args,profile,state,current,log=logs.append) is None
    assert any("Lowest level first: 'Deaths in the Family' (level 14)" in line
               and 'above his level' in line for line in logs)


def test_a_hand_in_at_his_own_level_comes_before_harder_work():
    # Live 20261221-010933: level 17 Arlan left Resting in Pieces and Rot Hide
    # Origins (17, both done) for Beren's Peril (21).
    profile,state,current,args=fixture()
    family=replace(state.quests[0],level=14)
    letter=replace(state.quests[1],level=11)
    state=replace(state,quests=(family,letter))
    logs=[]
    ready=choose_ready_turnin(args,profile,state,current,log=logs.append)
    assert ready is not None and ready.quest_id==letter.quest_id
    assert not any('before handing in' in line for line in logs)


def test_a_quest_object_receiver_is_a_local_hand_in():
    # Live 20261213-212047: The Hidden Niche (hand-in at the Dusty Shelf) was
    # 'deferred: no verified same-map receiver'.
    import xml.etree.ElementTree as ET
    from wotlkbuddy.questing.realm_profile import local_relation_step
    root=Path(__file__).resolve().parents[1]/'datadb'
    node=next(q for q in ET.parse(root/'QuestCatalog.realm.xml').getroot().iter('Quest') if q.get('id')=='461')
    db=NS(path=str(root/'CreatureSpawns.db'),find=lambda *a:())
    step=local_relation_step(node,'turnin',db,NS(map_id=0,position=Vec3(1000,700,60)))
    assert step is not None and step.giver_type=='object' and step.npc_name=='Dusty Shelf'


def test_a_lower_level_hand_in_comes_before_higher_work_not_yet_started():
    """The operator 20261219: lower-level hand-ins first (Ride to the Undercity
    and A Recipe For Death waited all run behind The Dead Fields at 0%)."""
    profile,state,current,args=fixture()
    untouched=QuestRecord(354,11,False,'Deaths in the Family',(
        QuestObjective(1,False,'item',"Nissa's Remains: 0/1"),QuestObjective(2,False,'item',"Gregor's Remains: 0/1"),
        QuestObjective(3,False,'item',"Thurman's Remains: 0/1")))
    state=replace(state,quests=(untouched,state.quests[1]))
    assert choose_ready_turnin(args,profile,state,current,log=lambda _:None).quest_id==361


def test_the_lowest_level_ready_hand_in_goes_first_not_the_nearest():
    from wotlkbuddy.questing.quest_batching import nearest_ready
    profile,state,current,args=fixture()
    letter=state.quests[1]
    state=replace(state,quests=(letter,))
    assert nearest_ready(profile,state,current).quest_id==361
    from wotlkbuddy.questing import quest_batching
    ranks=[]
    real=quest_batching.next_ready_profile_turnin
    quest_batching.next_ready_profile_turnin=lambda p,s,excluded=(),rank=None: ranks.append(rank) or None
    try:
        nearest_ready(profile,state,current)
    finally:
        quest_batching.next_ready_profile_turnin=real
    far_low=NS(quest_id=361)
    assert ranks[0](far_low)[:2]==(1,8)             # a safe road, then quest level


def test_a_hand_in_across_stronger_country_does_not_jump_the_queue():
    """The operator 20261219: a completed quest handed in at Tarren Mill once
    walked him off the road into creatures he could not beat."""
    from wotlkbuddy.questing.quest_batching import safe_road
    me=NS(player=NS(level=15),resources=NS(race_token='Scourge'))
    dead_fields=NS(map_id=0,position=Vec3(1019.8,1526.8,32.5))
    assert safe_road(me,dead_fields,Vec3(1434.48,404.85,-85.2))      # the Undercity: Silverpine and Tirisfal
    assert not safe_road(me,dead_fields,Vec3(-36.0,-920.0,55.0))     # Tarren Mill: Hillsbrad's level 20+ country
    assert not safe_road(me,dead_fields,None)


def test_a_ready_hand_in_below_the_lower_work_goes_first(monkeypatch):
    # Live 20261221-153252: The Hidden Niche (18) ready 180y away; Journey to
    # Hillsbrad (20) ranked first, Beren's Peril (21) was 'lower' than that,
    # and he walked 1100 yards off with the Niche still in his bags.
    from wotlkbuddy.questing import quest_batching as qb
    root=Path(__file__).resolve().parents[1]/'src/wotlkbuddy/questing_profiles/Profile v3/Horde'
    profile=load_questing_profile(root/'Extra Zones_Silverpine Forest.xml')
    base=snap()
    niche=QuestRecord(461,18,True,'The Hidden Niche',())
    journey=QuestRecord(493,20,True,'Journey to Hillsbrad Foothills',())
    peril=QuestRecord(516,21,False,"Beren's Peril",(QuestObjective(1,False,'monster','Ravenclaw Guardian slain: 0/6'),))
    state=replace(base,player=replace(base.player,level=19),quests=(niche,journey,peril))
    current=NS(map_id=0,position=Vec3(793.18,700.30,53.30))
    args=Namespace(only='objectives',_continuous_training_check=True)
    monkeypatch.setattr(qb,'nearest_ready',lambda *a,**k:journey)
    monkeypatch.setattr(qb,'lower_level_work',lambda *a,**k:NS(quest_id=516,title="Beren's Peril"))
    logs=[]
    chosen=choose_ready_turnin(args,profile,state,current,log=logs.append)
    assert chosen is not None and chosen.quest_id==461
    assert any("handing in 'The Hidden Niche' (level 18) before \"Beren's Peril\"" in line for line in logs)


def test_a_rare_on_the_floor_below_the_receiver_does_not_make_the_road_unsafe():
    # The operator, 20261221: Snarlmane (23) is in the room under the Dusty Shelf;
    # stay out of his room and he never sees you.
    from wotlkbuddy.questing.quest_batching import safe_road
    base=snap()
    state=replace(base,player=replace(base.player,level=19))
    current=NS(map_id=0,position=Vec3(793.18,700.30,53.30))
    assert safe_road(state,current,Vec3(971.939,704.891,85.0009))


def test_a_hand_in_close_by_comes_before_a_journey(monkeypatch):
    """Live 20261228-055726: 700 yards from Ziz Fizziks (21) he set out for Ratchet, 4600 yards, with Mebok's (20)."""
    from wotlkbuddy.questing import quest_batching as qb
    far={1069:4610.,1483:700.}
    quests=(NS(quest_id=1069,level=20,complete=True),NS(quest_id=1483,level=21,complete=True))
    monkeypatch.setattr(qb,'receiver_distance',lambda p,q,o:far[q])
    monkeypatch.setattr(qb,'receiver_position',lambda p,q:None)
    monkeypatch.setattr(qb,'safe_road',lambda *a:True)
    monkeypatch.setattr(qb,'next_ready_profile_turnin',lambda p,s,excluded=(),rank=None:
                        min((q for q in quests if q.quest_id not in excluded),key=rank,default=None))
    state,here=NS(player=NS(level=27),quests=quests),NS(position=None)
    assert qb.nearest_ready(None,state,here).quest_id==1483
    far[1483]=3200.
    assert qb.nearest_ready(None,state,here).quest_id==1069
    assert qb.nearest_ready(None,state,here,excluded=(1069,1483)) is None
