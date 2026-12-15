from dataclasses import replace
from types import SimpleNamespace as NS
import pytest
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy,manageable_corridor_budget,survey_spatial_pull


def scenario():
    enemies=tuple(Enemy(f'guard{i}',1540,f'Guard {i}',Vec3(24,i*2,0),9,'normal',210)
                  for i in range(3))
    chosen=enemies[0]
    state=NS(player=NS(guid='mage',target_guid=chosen.guid,target_name=chosen.name,
        dead=False,in_combat=False,health=237,max_health=237,level=14),
        resources=NS(mana=643,max_mana=673),
        mage_supplies=NS(bandage_totals=(0,5)+(0,)*12),  # a way to heal mid-fight
        combat_target=NS(entry_id=chosen.entry,attackable=True,dead=False,
            health=chosen.health,reaction=2,level=chosen.level,classification='normal'))
    return state,enemies


def test_full_survey_accepts_weak_trio_when_no_isolated_window(monkeypatch):
    from wotlkbuddy.questing import pull_windows
    state,enemies=scenario()
    monkeypatch.setattr(pull_windows,'observe_isolated_pull',lambda state,*a,**kw:(state,None))
    where=NS(map_id=0,position=Vec3(0,0,0))
    awareness=NS(survey=lambda *a,**k:(state,enemies,()),
                 acquire=lambda *a:state)
    logs=[]
    _,plan=survey_spatial_pull(initial=state,driver=NS(assessing_travel_corridor=True),
        awareness=awareness,position=where,chosen_guid=enemies[0].guid,
        player_position=lambda s:where,target_position=lambda s:enemies[0].position,
        quest_entries=(1665,),log=logs.append,sleep=lambda _:None)
    assert plan.allowed and plan.enemies==enemies
    assert 'whole-group combat budget approved' in logs[0]
    assert manageable_corridor_budget(state.player,state.resources,enemies)


@pytest.mark.parametrize('changes',[
    {'classification':'elite'},
    {'level':13},
    {'level':None},
    {'entry':1538},
    {'health':1000},
    {'classification':'unknown'},
])
def test_trio_fast_path_does_not_override_danger_or_control_requirements(changes):
    from wotlkbuddy.questing.encounter import approved_corridor_trio
    state,enemies=scenario()
    pack=(*enemies[:2],replace(enemies[2],**changes))
    assert approved_corridor_trio(state,pack[0],pack,(),NS(assessing_travel_corridor=True),
                                  (),lambda _:None) is None


def test_low_resources_and_unknown_adds_do_not_authorize_group():
    from wotlkbuddy.questing.encounter import approved_corridor_trio
    state,enemies=scenario()
    driver=NS(assessing_travel_corridor=True)
    assert approved_corridor_trio(state,enemies[0],enemies,(object(),),driver,(),lambda _:None) is None
    state.resources.mana=300
    assert approved_corridor_trio(state,enemies[0],enemies,(),driver,(),lambda _:None) is None


def ancestor_scenario():
    state,enemies=scenario()
    enemies=tuple(replace(e,entry=1534,name='Wailing Ancestor',level=10,
                          health=198,position=Vec3(30,i*4,-8),
                          classification='normal' if i==0 else 'unknown')
                  for i,e in enumerate(enemies))
    target=state.combat_target
    target.entry_id=1534
    target.level=10
    target.health=198
    state.resources.mana=673
    return state,enemies


def test_required_ancestor_trio_does_not_wait_for_perfect_isolation(monkeypatch):
    from wotlkbuddy.questing import pull_windows
    state,enemies=ancestor_scenario()
    def unexpected(*a,**kw):
        pytest.fail('Manageable quest trio should engage before patrol observation')
    monkeypatch.setattr(pull_windows,'observe_isolated_pull',unexpected)
    where=NS(map_id=0,position=Vec3(0,0,0))
    awareness=NS(survey=lambda *a,**k:(state,enemies,()),acquire=lambda *a:state)
    logs=[]
    _,plan=survey_spatial_pull(initial=state,driver=NS(),
        awareness=awareness,position=where,chosen_guid=enemies[0].guid,
        player_position=lambda s:where,target_position=lambda s:enemies[0].position,
        quest_entries=(1534,),log=logs.append,sleep=unexpected)
    assert plan.allowed and plan.enemies==enemies
    assert 'no isolated pull window required' in logs[0]


@pytest.mark.parametrize('changes',[
    {'classification':'elite'}, {'level':11}, {'level':None},
    {'entry':1538}, {'entry':999999}, {'health':400},
])
def test_descriptor_trio_quest_budget_retains_combat_limits(changes):
    from wotlkbuddy.questing.encounter import approved_corridor_trio
    state,enemies=ancestor_scenario()
    pack=(*enemies[:2],replace(enemies[2],**changes))
    assert approved_corridor_trio(state,pack[0],pack,(),NS(),(1534,),lambda _:None) is None


def test_objective_trio_does_not_ignore_extra_enemies_or_low_resources():
    from wotlkbuddy.questing.encounter import approved_corridor_trio
    state,enemies=ancestor_scenario()
    def approve(pack=enemies,unknown=()):
        return approved_corridor_trio(state,pack[0],pack,unknown,NS(),(1534,),lambda _:None)
    assert approve() is not None
    assert approve((*enemies,replace(enemies[2],guid='fourth'))) is None
    assert approve(unknown=(object(),)) is None
    state.resources.mana=350
    assert approve() is None


def test_larger_census_does_not_turn_distant_enemies_into_linked_pack():
    from wotlkbuddy.questing.encounter import approved_corridor_trio
    state,enemies=ancestor_scenario()
    where=NS(map_id=0,position=Vec3(0,0,0))
    distant=replace(enemies[2],guid='far',position=Vec3(-36,0,0))
    pack=(*enemies,distant)
    plan=approved_corridor_trio(state,pack[0],pack,(),NS(),(1534,),lambda _:None,where)
    assert plan.allowed and plan.enemies==enemies
    close=replace(distant,position=Vec3(31,2,-8))
    assert approved_corridor_trio(state,pack[0],(*enemies,close),(),NS(),
                                  (1534,),lambda _:None,where) is None


@pytest.mark.parametrize('mana,count',[(491,2),(502,2),(563,3)])
def test_crypt_ordinary_guard_acquisition_failure_does_not_block_movement(mana,count):
    from wotlkbuddy.questing.threat_scan import weaker_corridor,acquire_travel_target
    state,enemies=ancestor_scenario()
    enemies=tuple(replace(e,classification='normal',level=9 if i==0 else 10,
                          health=176 if i==0 else 198) for i,e in enumerate(enemies[:count]))
    state.resources.mana=mana
    assert weaker_corridor(state,enemies,(),[e.position for e in enemies])
    missed=replace(enemies[0],guid='different')
    state.player.target_guid=missed.guid
    # Not castable at acquisition time: the contract here is the checked advance,
    # so no same-name substitute may turn this into a pull.
    state.combat_target.fireball_in_range=False
    awareness=NS(acquire=lambda *a:state)
    driver=NS()
    candidates=[(30,e.guid,e.entry) for e in enemies]
    result=acquire_travel_target(state,candidates,awareness=awareness,driver=driver,
        fresh=lambda s:s,max_targets=7,pack_positions=[e.position for e in enemies],
        log=lambda _:None,weak=True)
    assert result==(state,None,None)
    assert not hasattr(driver,'dangerous_hunt_positions')


def test_closer_acquisition_budget_does_not_relax_actual_pull_limits():
    state,enemies=ancestor_scenario()
    enemies=tuple(replace(e,classification='normal') for e in enemies[:2])
    state.resources.mana=491
    assert not manageable_corridor_budget(state.player,state.resources,enemies)
    assert manageable_corridor_budget(state.player,state.resources,enemies,approach=True)
    for changed in (replace(enemies[1],classification='elite'),replace(enemies[1],level=14)):
        assert not manageable_corridor_budget(state.player,state.resources,(enemies[0],changed),approach=True)
    state.resources.mana=300
    assert not manageable_corridor_budget(state.player,state.resources,enemies,approach=True)


@pytest.mark.parametrize('count',[2,3,4])
@pytest.mark.parametrize('visible',[False,True])
def test_weak_crypt_guards_at_bend_allow_pull_or_checked_advance(count,visible):
    from wotlkbuddy.questing.threat_scan import weaker_corridor,corridor_pack_gate
    state,enemies=ancestor_scenario()
    state.resources.mana=444
    pack=tuple(replace(enemies[i%3],guid=f'guard{i}',entry=1530 if i%2 else 1534,
                       level=11 if i%2 else 9,health=222 if i%2 else 176,
                       classification='normal' if i==0 else 'unknown',
                       position=Vec3(16+i,2*i,0)) for i in range(count))
    # Off-corridor ordinary observations are not part of the projected pull.
    off_route=replace(pack[0],guid='off-route',position=Vec3(-32,0,0))
    positions=[m.position for m in pack]
    driver=NS()
    weak=weaker_corridor(state,(*pack,off_route),(),positions,driver,origin=Vec3(0,0,0))
    assert weak
    candidates=[(16.,pack[0].guid,pack[0].entry)] if visible else []
    blocked=[(17.,m.guid) for m in (pack[1:] if visible else pack)]
    kept,_=corridor_pack_gate(candidates,blocked,awareness=NS(),assess=lambda *_:None,
        enemies=(*pack,off_route),unknown=(),origin=Vec3(0,0,0),crowd_limit=2,
        weak=weak,driver=driver,pack_positions=positions,detection_yards=35)
    assert kept==candidates
    assert not hasattr(driver,'dangerous_hunt_positions')
    # This only authorizes approach; it never authorizes a four-enemy cast.
    if count==4:
        assert not manageable_corridor_budget(state.player,state.resources,pack)


@pytest.mark.parametrize('change',[
    {'classification':'elite'}, {'level':None}, {'level':14}, {'entry':1538},
])
def test_cave_gate_retains_actual_danger_rejection(change):
    from wotlkbuddy.questing.threat_scan import weaker_corridor,corridor_pack_gate
    from wotlkbuddy.live.control import LiveControlError
    state,enemies=ancestor_scenario()
    pack=(enemies[0],replace(enemies[1],**change))
    positions=[m.position for m in pack]
    driver=NS()
    weak=weaker_corridor(state,pack,(),positions,driver)
    assert not weak
    with pytest.raises(LiveControlError,match='Possible pack behind cave bend'):
        corridor_pack_gate([],[(17.,m.guid) for m in pack],awareness=NS(),
            assess=lambda *_:None,enemies=pack,unknown=(),origin=Vec3(0,0,0),
            crowd_limit=2,weak=weak,driver=driver,pack_positions=positions,detection_yards=35)


@pytest.mark.parametrize('step,blocked_count',[(4,2),(6,2)])
def test_logged_tomb_bend_recovers_here_and_preserves_forward_route(step,blocked_count):
    from wotlkbuddy.questing.threat_scan import local_corridor_observation,weaker_corridor,corridor_pack
    from unittest.mock import Mock
    state,enemies=ancestor_scenario()
    state.player.health=191
    state.resources.mana=392
    pack=tuple(replace(e,entry=1530,classification='normal',level=11-i,
                      health=222 if i==0 else 198,position=Vec3(14+i*3,0,0))
               for i,e in enumerate(enemies[:2]))
    where=NS(map_id=0,position=Vec3(0,0,0))
    def recover(s):
        s.player.health=237
        s.resources.mana=673
        return s
    driver=NS(recover_corridor_resources=Mock(side_effect=recover))
    awareness=NS(survey=lambda *a,**k:(state,pack,()))
    result,observed,unknown,candidates,behind,points,stop=local_corridor_observation(
        state,where,[Vec3(step,0,0)],driver=driver,awareness=awareness,
        fresh=lambda s,*a:s,blocked=set(),detection_yards=35,corridor_yards=12,
        direct_path_clear=lambda a,b:False,log=lambda _:None)
    driver.recover_corridor_resources.assert_called_once()
    # The realm gives Rotting Ancestor an 18-yard detection circle, so at either
    # step both guards' circles cross the route still ahead: a guard that will
    # pull itself as Detour walks past counts toward encounter strength.
    assert not stop and not candidates and len(behind)==blocked_count
    assert corridor_pack(observed,points,where.position)==pack
    assert weaker_corridor(result,observed,unknown,points,driver,origin=where.position)
    assert not getattr(driver,'dangerous_hunt_positions',[])


def test_patrol_opens_firing_line_before_walking_round_corner():
    from wotlkbuddy.questing.threat_scan import local_corridor_observation
    state,enemies=ancestor_scenario()
    where=NS(map_id=0,position=Vec3(0,0,0))
    guard=replace(enemies[0],position=Vec3(16,0,0))
    frames=iter([(guard,), (replace(guard,position=Vec3(18,0,0)),),
                 (replace(guard,position=Vec3(21,0,0)),)])
    awareness=NS(survey=lambda *a,**k:(state,next(frames),()))
    driver=NS(active_quest_entries=(1658,),combat_position=lambda _:where)
    _,_,_,candidates,behind,_,stop=local_corridor_observation(
        state,where,[Vec3(6,0,0)],driver=driver,awareness=awareness,
        fresh=lambda s,*a:s,blocked=set(),detection_yards=35,corridor_yards=12,
        direct_path_clear=lambda a,b:b.x>=21,log=lambda _:None)
    assert not stop and candidates==[(21.,guard.guid,guard.entry)] and not behind


def test_recently_bandaged_waits_for_live_aura_and_yields_to_aggro():
    from wotlkbuddy.combat.controlled_recovery import wait_first_aid_ready
    from unittest.mock import Mock
    state,_=ancestor_scenario()
    state.recently_bandaged=True
    cleared=NS(player=NS(in_combat=False,dead=False),recently_bandaged=False)
    fresh=Mock(side_effect=[state,cleared])
    assert wait_first_aid_ready(state,fresh=fresh,log=lambda _:None) is cleared
    assert fresh.call_count==2
    aggro=NS(player=NS(in_combat=True,dead=False),recently_bandaged=True)
    fresh=Mock(return_value=aggro)
    assert wait_first_aid_ready(state,fresh=fresh,log=lambda _:None) is aggro
    fresh.assert_called_once()


def test_camera_probe_requires_exact_live_hover_before_click():
    from wotlkbuddy.questing.awareness import hover_acquire_guard
    from unittest.mock import Mock
    state,pack=ancestor_scenario()
    guard=pack[0]
    state.player.target_guid='wrong'
    state.mouse_world_dead=False
    state.mouse_world_guid='wrong'
    where=NS(map_id=0,position=Vec3(0,0,0),facing_rad=0.)
    mouse=NS(move=Mock(),orbit_view=Mock(),left_click=Mock())
    driver=NS(corpse_mouse=lambda:mouse,combat_position=lambda _:where)
    def fresh(s):
        if mouse.left_click.call_count:
            s.player.target_guid=guard.guid
        elif mouse.orbit_view.call_count:
            s.mouse_world_guid=guard.guid
        return s
    aware=NS(driver=driver,_guard=Mock(),_fresh=fresh,log=Mock())
    assert hover_acquire_guard(aware,state,guard.guid,guard.entry).player.target_guid==guard.guid
    mouse.orbit_view.assert_called_once_with(80)
    mouse.left_click.assert_called_once()


def trivial_bonecaster_scenario():
    state,enemies=scenario()
    pack=tuple(replace(enemies[i%3],guid=f'bonecaster{i}',entry=1522,
                       name='Darkeye Bonecaster',level=7,health=126,
                       position=Vec3(24,i*2,0),
                       classification='normal' if i==0 else 'unknown')
               for i in range(4))
    chosen=pack[0]
    state.player.target_guid=chosen.guid
    state.player.target_name=chosen.name
    state.combat_target.entry_id=chosen.entry
    state.combat_target.level=chosen.level
    state.combat_target.health=chosen.health
    state.resources.mana=673
    return state,pack


def test_trivial_corridor_casters_engage_without_patrol_wait(monkeypatch):
    from wotlkbuddy.questing import pull_windows
    state,pack=trivial_bonecaster_scenario()
    def unexpected(*a,**kw):
        pytest.fail('Trivial census must not enter patrol isolation loop')
    monkeypatch.setattr(pull_windows,'observe_isolated_pull',unexpected)
    where=NS(map_id=0,position=Vec3(0,0,0))
    awareness=NS(survey=lambda *a,**kw:(state,pack,()),acquire=lambda *a:state)
    _,plan=survey_spatial_pull(initial=state,driver=NS(assessing_travel_corridor=True),
        awareness=awareness,position=where,chosen_guid=pack[0].guid,
        player_position=lambda s:where,target_position=lambda s:pack[0].position,
        quest_entries=(1658,),log=lambda _:None,sleep=unexpected)
    assert plan.allowed and plan.enemies==pack


@pytest.mark.parametrize('changes',[{'classification':'elite'},{'level':12},
                                    {'level':None},{'health':500}])
def test_trivial_corridor_budget_rejects_dangerous_add(changes):
    from wotlkbuddy.questing.encounter import approved_trivial_corridor
    state,pack=trivial_bonecaster_scenario()
    pack=(*pack[:-1],replace(pack[-1],**changes))
    assert approved_trivial_corridor(state,pack[0],pack,(),
        NS(assessing_travel_corridor=True),(),lambda _:None) is None


def test_trivial_corridor_budget_rejects_low_resources_unknowns_and_extra_adds():
    from wotlkbuddy.questing.encounter import approved_trivial_corridor
    state,pack=trivial_bonecaster_scenario()
    def approve(enemies=pack,unknown=()):
        return approved_trivial_corridor(state,pack[0],enemies,unknown,
            NS(assessing_travel_corridor=True),(),lambda _:None)
    # The Darkeye Bonecaster casts, and the trivial fast path trades hits with
    # things that walk at him: this pack waits for an isolated window now
    # (live 20261215-160541, three trivial pulls and 14 deaths later).
    assert approve() is None
    # Two of them, still refused: the caster check is the reason, not the count.
    assert approve(pack[:2]) is None
    pair=tuple(replace(e,entry=1540,name='Deathguard') for e in pack[:2])
    state.combat_target.entry_id=1540
    def ok(enemies=pair,unknown=()):
        return approved_trivial_corridor(state,pair[0],enemies,unknown,
            NS(assessing_travel_corridor=True),(),lambda _:None)
    assert ok() is not None
    assert ok((*pair,replace(pair[1],guid='third'))) is None
    assert ok(unknown=(object(),)) is None
    # One mob too sturdy for the fast path (80% of the mage's health).
    assert ok(tuple(replace(e,health=220) if i else e for i,e in enumerate(pair))) is None
    # Gray mobs need only 40% mana (live: two level 7 Darkhounds blocked a
    # trainer trip at 62%); below that the pull still waits for rest.
    state.resources.mana=400
    assert ok() is not None
    state.resources.mana=200
    assert ok() is None


def weak_chain_scenario():
    state,pack=trivial_bonecaster_scenario()
    chosen=replace(pack[0],position=Vec3(17.5,0,0))
    # Each successive enemy is near its predecessor, but not necessarily
    # near the selected target or player. This is not proof of social aggro.
    enemies=(chosen,*(replace(pack[i%4],guid=f'chain{i}',
        position=Vec3(17.5+i*10,0,0),level=8 if i%2 else 9,
        classification='normal' if i%2 else 'unknown',health=148 if i%2 else 166)
        for i in range(1,7)))
    where=NS(map_id=0,position=Vec3(0,0,0))
    state.resources.mana=561
    return state,enemies,where


def test_weak_chain_does_not_block_exact_corridor_pull(monkeypatch):
    from wotlkbuddy.questing import pull_windows
    from wotlkbuddy.questing.encounter import assess_encounter
    state,enemies,where=weak_chain_scenario()
    baseline=assess_encounter(state.player,state.resources,where.position,enemies[0],enemies)
    assert len(baseline.enemies)==2  # only the neighbour of the target, no mob-to-mob chain
    def unexpected(*a,**kw):
        pytest.fail('Bounded direct weak pull must not enter patrol wait')
    monkeypatch.setattr(pull_windows,'observe_isolated_pull',unexpected)
    awareness=NS(survey=lambda *a,**kw:(state,enemies,()),acquire=lambda *a:state)
    _,plan=survey_spatial_pull(initial=state,driver=NS(assessing_travel_corridor=True),
        awareness=awareness,position=where,chosen_guid=enemies[0].guid,
        player_position=lambda s:where,target_position=lambda s:enemies[0].position,
        quest_entries=(1658,),log=lambda _:None,sleep=unexpected)
    assert plan.allowed and plan.enemies==enemies[:2]


def test_four_direct_weak_enemies_at_logged_mana_are_manageable():
    from wotlkbuddy.questing.encounter import approved_direct_weak_corridor
    state,pack=trivial_bonecaster_scenario()
    pack=tuple(replace(e,classification='normal',level=7 if i%2==0 else 8,
                       health=(126,143,126,148)[i]) for i,e in enumerate(pack))
    state.resources.mana=561
    where=NS(position=Vec3(0,0,0))
    plan=approved_direct_weak_corridor(state,pack[0],pack,(),
        NS(assessing_travel_corridor=True),where,lambda _:None)
    assert plan.allowed and plan.enemies==pack


def test_direct_weak_policy_preserves_danger_and_resource_limits():
    from wotlkbuddy.questing.encounter import approved_direct_weak_corridor
    state,enemies,where=weak_chain_scenario()
    driver=NS(assessing_travel_corridor=True)
    def approve(pack=enemies,unknown=(),actor=driver):
        return approved_direct_weak_corridor(state,pack[0],pack,unknown,actor,where,lambda _:None)
    assert approve()
    assert approve((*enemies[:-1],replace(enemies[-1],classification='elite'))) is None
    assert approve((*enemies[:-1],replace(enemies[-1],level=14))) is None
    assert approve(unknown=(object(),)) is None
    assert approve(actor=NS()) is None
    crowded=tuple(replace(e,position=Vec3(17.5,i,0)) for i,e in enumerate(enemies))
    assert approve(crowded) is None
    state.resources.mana=400
    assert approve() is None


def test_wailing_ancestor_corridor_uses_direct_budget_before_patrol_wait(monkeypatch):
    from wotlkbuddy.questing import pull_windows
    state,pack=ancestor_scenario()
    chosen=replace(pack[0],level=9,health=176,position=Vec3(24.4,0,0))
    state.combat_target.level=9
    state.combat_target.health=176
    state.resources.max_mana=748
    state.resources.mana=748
    add=replace(pack[1],level=10,health=198,position=Vec3(30,0,0))
    distant=replace(pack[2],position=Vec3(44,0,0))
    fourth=replace(distant,guid='fourth',position=Vec3(40,15,0))
    census=(chosen,add,distant,fourth)
    def unexpected(*a,**kw):
        pytest.fail('Approved ordinary weak pair must not wait for patrol isolation')
    monkeypatch.setattr(pull_windows,'observe_isolated_pull',unexpected)
    where=NS(map_id=0,position=Vec3(0,0,0))
    awareness=NS(survey=lambda *a,**kw:(state,census,()),acquire=lambda *a:state)
    _,plan=survey_spatial_pull(initial=state,driver=NS(assessing_travel_corridor=True),
        awareness=awareness,position=where,chosen_guid=chosen.guid,
        player_position=lambda _:where,target_position=lambda _:chosen.position,
        quest_entries=(1658,),log=lambda _:None,sleep=unexpected)
    assert plan.allowed and plan.enemies==(chosen,add)


@pytest.mark.parametrize('mana',[502,534,577,592,606])
def test_rejected_weak_pair_restores_resources_and_reassesses_in_place(mana):
    from wotlkbuddy.questing.encounter import PullPlan
    from wotlkbuddy.questing.threat_scan import recover_rejected_corridor
    from unittest.mock import Mock
    state,pack=ancestor_scenario()
    pair=tuple(replace(e,classification='normal',level=10 if i else 9)
               for i,e in enumerate(pack[:2]))
    state.resources.max_mana=748
    state.resources.mana=mana
    denied=PullPlan(False,pair,'linked group exceeds conservative Mage combat budget')
    allowed=PullPlan(True,pair,'approved')
    def rest(s):
        s.resources.mana=748
        return s
    driver=NS(recover_corridor_resources=Mock(side_effect=rest))
    assess=Mock(return_value=(state,allowed))
    result,plan,recovered=recover_rejected_corridor(state,denied,driver=driver,
        assess=assess,guard=lambda _:None,log=lambda _:None)
    assert result.resources.mana==748 and plan.allowed and recovered
    driver.recover_corridor_resources.assert_called_once_with(state)
    assess.assert_called_once()


def test_recovery_never_reassesses_during_new_aggro():
    from wotlkbuddy.questing.encounter import PullPlan
    from wotlkbuddy.questing.threat_scan import recover_rejected_corridor
    from unittest.mock import Mock
    state,pack=ancestor_scenario()
    state.resources.mana=500
    denied=PullPlan(False,pack[:2],'linked group exceeds conservative Mage combat budget')
    def rest(s):
        s.player.in_combat=True
        return s
    assess=Mock()
    driver=NS(recover_corridor_resources=Mock(side_effect=rest))
    result,_,recovered=recover_rejected_corridor(state,denied,driver=driver,
        assess=assess,guard=lambda _:None,log=lambda _:None)
    assert result.player.in_combat and recovered
    assess.assert_not_called()


def logged_bend_scenario():
    state,pack=ancestor_scenario()
    state.resources.max_mana=748
    state.resources.mana=748
    enemies=tuple(replace(pack[i%3],guid=f'bend{i}',entry=1530 if i!=1 else 1534,
        position=Vec3(x,0,0),level=11 if i!=1 else 10,
        health=222 if i!=1 else 198) for i,x in enumerate((13.8,22.5,15.5,23.2)))
    return state,enemies


def test_crypt_bend_observe_then_advance_without_geographic_rejection():
    from wotlkbuddy.questing.threat_scan import corridor_advance_allowed,corridor_pack_gate
    state,enemies=logged_bend_scenario()
    origin=Vec3(0,0,0)
    path=(Vec3(4,0,0),)
    driver=NS(active_quest_entries=(1658,))
    behind=[(e.position.distance_to(origin),e.guid) for e in enemies]
    points=[e.position for e in enemies]
    logs=[]
    assert corridor_advance_allowed(state,enemies,(),points,origin,path,[],behind,driver,logs.append)
    candidates,_=corridor_pack_gate([],behind,awareness=NS(),assess=lambda *_:None,
        enemies=enemies,unknown=(),origin=origin,crowd_limit=2,weak=True,
        driver=driver,pack_positions=points,detection_yards=35)
    assert not candidates and not hasattr(driver,'dangerous_hunt_positions')
    assert any('one checked forward leg' in msg for msg in logs)


def test_bend_step_is_not_permission_to_walk_into_strong_or_crowded_threats():
    from wotlkbuddy.questing.threat_scan import weak_bend_step
    state,enemies=logged_bend_scenario()
    origin=Vec3(0,0,0)
    driver=NS(active_quest_entries=(1658,))
    def allowed(pack=enemies,path=(Vec3(4,0,0),),unknown=(),candidates=()):
        return weak_bend_step(state,pack,unknown,[m.position for m in pack],origin,path,
            candidates,[(m.position.distance_to(origin),m.guid) for m in pack],driver)
    assert allowed()
    assert not allowed((*enemies[:-1],replace(enemies[-1],classification='elite')))
    assert not allowed((*enemies[:-1],replace(enemies[-1],entry=1538)))
    assert not allowed(tuple(replace(m,position=Vec3(8,i,0)) for i,m in enumerate(enemies)))
    assert not allowed(path=(Vec3(15,0,0),))
    assert not allowed(unknown=(object(),))
    assert not allowed(candidates=((14,enemies[0].guid,enemies[0].entry),))
    state.resources.mana=400
    assert not allowed()


def test_camera_pitch_finds_guard_without_character_steering():
    from wotlkbuddy.questing.awareness import hover_acquire_guard
    from unittest.mock import Mock
    state,pack=ancestor_scenario()
    guard=pack[0]
    state.player.target_guid='wrong'
    state.mouse_world_dead=False
    state.mouse_world_guid='wrong'
    where=NS(map_id=0,position=Vec3(0,0,0),facing_rad=0.)
    mouse=NS(move=Mock(),orbit_view=Mock(),tilt_view=Mock(),left_click=Mock())
    driver=NS(corpse_mouse=lambda:mouse,combat_position=lambda _:where)
    def fresh(s):
        if mouse.left_click.call_count:
            s.player.target_guid=guard.guid
        elif mouse.tilt_view.call_count:
            s.mouse_world_guid=guard.guid
        return s
    aware=NS(driver=driver,_guard=Mock(),_fresh=fresh,log=Mock())
    assert hover_acquire_guard(aware,state,guard.guid,guard.entry).player.target_guid==guard.guid
    mouse.tilt_view.assert_called_once_with(65)
    mouse.orbit_view.assert_not_called()
    mouse.left_click.assert_called_once()


def test_a_trio_with_no_potion_and_no_bandage_is_not_approached():
    """Live: three Moonrage Gluttons, no potion, no bandage; died in 25 s."""
    from wotlkbuddy.questing.threat_scan import weaker_corridor
    state,enemies=scenario()
    state.mage_supplies=NS(bandage_totals=(0,)*14)
    positions=[e.position for e in enemies]
    assert not weaker_corridor(state,enemies,(),positions,NS(),origin=Vec3(0,0,0))
    state.mage_supplies=NS(bandage_totals=(0,5)+(0,)*12)
    assert weaker_corridor(state,enemies,(),positions,NS(),origin=Vec3(0,0,0))
