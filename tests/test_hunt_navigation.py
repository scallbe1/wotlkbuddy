"""Quest-camp navigation boundary tests."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_navigation import navigate_hunt
from wotlkbuddy.live.control import LiveControlError


def context(position, *, actual_pid=42):
    state = NS(player=NS(in_combat=False))
    world = NS(x=position.x, y=position.y, z=position.z, position=position,
               map_id=0, player_guid='character')
    return state, dict(pid=42, guid='character', quest_id=364, capture=Mock(),
                       driver=Mock(), nav=Mock(), world_position=lambda _: (actual_pid, world),
                       guard=Mock(), fresh=Mock(), travel=Mock(), max_seconds=900,
                       now=lambda: 0, started=0, log=Mock())


def test_same_floor_arrival_does_not_start_navigation():
    state, args = context(Vec3(10, 10, 10))
    assert navigate_hunt(state, Vec3(11, 11, 10), **args) is state
    args['nav'].find_path.assert_not_called()
    args['travel'].assert_not_called()


def test_same_xy_wrong_floor_is_not_arrival():
    state, args = context(Vec3(10, 10, 10))
    with pytest.raises(LiveControlError, match='different heights/floors'):
        navigate_hunt(state, Vec3(10, 10, 20), **args)
    args['nav'].find_path.assert_not_called()
    args['travel'].assert_not_called()


def test_changed_pid_aborts_before_route_query():
    state, args = context(Vec3(10, 10, 10), actual_pid=43)
    with pytest.raises(LiveControlError, match='PID changed'):
        navigate_hunt(state, Vec3(100, 100, 10), **args)
    args['nav'].find_path.assert_not_called()
    args['travel'].assert_not_called()


def test_loot_displacement_does_not_consume_height_replan_budget():
    start=Vec3(0,0,0)
    target=Vec3(100,0,0)
    initial,args=context(start)
    args['driver']=NS(emergency_stop_requested=lambda:False)
    positions=(start,Vec3(30,0,0),Vec3(35,4,0),Vec3(60,0,0),target)
    states=[NS(player=NS(in_combat=False),position=p) for p in positions]
    def locate(s):
        p=s.position
        return 42,NS(x=p.x,y=p.y,z=p.z,position=p,map_id=0,player_guid='character')
    args['world_position']=locate
    args['nav'].find_path.side_effect=lambda _,a,b:[a,b]
    args['fresh'].side_effect=states[1:]
    args['travel'].side_effect=[NS(stopped_reason=r) for r in (
        'Waypoint 2 is on another height/floor',
        'Threat scan changed player position; fresh Detour replan is required',
        'Threat scan changed player position; fresh Detour replan is required',
        'complete')]
    assert navigate_hunt(states[0],target,**args) is states[-1]
    assert args['nav'].find_path.call_count==4
    assert [c.args[1] for c in args['nav'].find_path.call_args_list]==list(positions[:-1])


def test_displacement_replan_rechecks_map_identity():
    initial,args=context(Vec3(0,0,0))
    args['driver']=NS(emergency_stop_requested=lambda:False)
    target=Vec3(100,0,0)
    initial_world=args['world_position'](initial)[1]
    out=NS(player=NS(in_combat=False))
    wrong=NS(x=5,y=0,z=0,position=Vec3(5,0,0),map_id=1,player_guid='character')
    args['world_position']=lambda s:(42,initial_world if s is initial else wrong)
    args['nav'].find_path.return_value=[initial_world.position,target]
    args['fresh'].return_value=out
    args['travel'].return_value=NS(stopped_reason='fresh Detour replan is required')
    with pytest.raises(LiveControlError,match='map/GUID/PID changed'):
        navigate_hunt(initial,target,**args)
    assert args['nav'].find_path.call_count==1


def test_open_road_hunt_uses_passive_route_scan():
    # The 2026-11-28 live run stopped to threat-scan every ~15y leg.
    # Open-road hunt travel must ride continuous W bursts with passive
    # checks and scan at most every 14y, matching gameobject approach.
    state, args = context(Vec3(10, 10, 10))
    args['nav'].find_path.return_value = [Vec3(10, 10, 10), Vec3(80, 10, 10)]
    args['travel'].return_value = NS(stopped_reason='complete')
    navigate_hunt(state, Vec3(80, 10, 10), **args)
    kwargs = args['travel'].call_args.kwargs
    assert kwargs['passive_route_scan'] is True
    assert kwargs['threat_check_yards'] == 14.0
    assert kwargs['continuous_forward'] is True


def test_precise_camp_approach_keeps_stopping_threat_scans():
    state, args = context(Vec3(10, 10, 10))
    args['travel'].return_value = NS(stopped_reason='complete')
    navigate_hunt(state, Vec3(12, 10, 10),
                  approach_path=[Vec3(10, 10, 10), Vec3(12, 10, 10)], **args)
    kwargs = args['travel'].call_args.kwargs
    assert kwargs['passive_route_scan'] is False
    assert kwargs['threat_check_yards'] == 6.0
    assert kwargs['continuous_forward'] is False


def test_long_prevalidated_corridor_uses_continuous_motion_with_precise_arrival():
    state,args=context(Vec3(0,0,0))
    path=[Vec3(x,0,0) for x in range(0,41,5)]
    args['travel'].return_value=NS(stopped_reason='complete')
    navigate_hunt(state,path[-1],approach_path=path,**args)
    kwargs=args['travel'].call_args.kwargs
    assert kwargs['continuous_forward'] is True
    assert kwargs['passive_route_scan'] is True
    assert kwargs['arrival_yards']==1.0
    assert kwargs['waypoint_spacing']==5.0


@pytest.mark.parametrize('reason',[
    'Target changed while turning for ranged pull',
    'Unsafe encounter: target changed while turning for ranged pull; fireball_in_range=False',
    'Unsafe encounter: could not acquire exact discovered hostile GUID',
    'Unsafe encounter: independent pull window changed; reobserve',
])
def test_target_loss_replans_same_destination_and_scans_again(reason):
    initial,args=context(Vec3(0,0,0))
    target=Vec3(40,0,0)
    args['nav'].find_path.return_value=[Vec3(0,0,0),target]
    fresh=NS(player=NS(in_combat=False))
    arrived=NS(player=NS(in_combat=False))
    args['fresh'].side_effect=[fresh,arrived]
    args['travel'].side_effect=[NS(stopped_reason=reason),NS(stopped_reason='complete')]
    assert navigate_hunt(initial,target,**args) is arrived
    assert args['travel'].call_count==2
    assert args['nav'].find_path.call_count==2


def test_target_loss_during_turn_hands_active_combat_back_to_caller():
    initial,args=context(Vec3(0,0,0))
    target=Vec3(40,0,0)
    args['nav'].find_path.return_value=[Vec3(0,0,0),target]
    engaged=NS(player=NS(in_combat=True))
    args['fresh'].return_value=engaged
    args['travel'].return_value=NS(stopped_reason='Unsafe encounter: target changed while turning for ranged pull')
    assert navigate_hunt(initial,target,**args) is engaged
    assert args['travel'].call_count==1


def test_repeated_target_loss_yields_objective_not_process_error():
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    initial,args=context(Vec3(0,0,0))
    target=Vec3(40,0,0)
    args['nav'].find_path.return_value=[Vec3(0,0,0),target]
    args['fresh'].return_value=initial
    args['travel'].return_value=NS(stopped_reason='Target changed while turning for ranged pull')
    with pytest.raises(EncounterRouteUnavailable,match='retry budget exhausted'):
        navigate_hunt(initial,target,**args)
    assert args['travel'].call_count==9


def test_turn_verification_reports_range_loss_without_claiming_guid_changed():
    from wotlkbuddy.questing.threat_scan import verify_turned_target
    target=NS(entry_id=1538,dead=False,attackable=True,reaction=2,fireball_in_range=False)
    state=NS(player=NS(target_guid='same-guid'),combat_target=target)
    with pytest.raises(LiveControlError,match='expected GUID=same-guid, selected=same-guid.*fireball_in_range=False'):
        verify_turned_target(state,'same-guid',1538)
    target.fireball_in_range=True
    verify_turned_target(state,'same-guid',1538)


@pytest.mark.parametrize('initial_calibration_failure',[False,True])
def test_failed_turn_recalibrates_and_replans(initial_calibration_failure):
    from wotlkbuddy.live.world_travel import _TURN_CALIBRATIONS
    initial,args=context(Vec3(0,0,0))
    keyboard=Mock()
    args['driver'].keyboard=keyboard
    _TURN_CALIBRATIONS[keyboard]=('character',0,-1,3.04)
    destination=Vec3(40,0,0)
    args['nav'].find_path.return_value=[Vec3(0,0,0),destination]
    args['fresh'].return_value=initial
    attempts=[]
    def travel(*a,**kw):
        attempts.append(1)
        if len(attempts)==1:
            assert keyboard in _TURN_CALIBRATIONS
            if initial_calibration_failure:
                raise LiveControlError('Turn key did not produce a plausible facing change')
            return NS(stopped_reason='Turn key did not rotate toward waypoint')
        assert keyboard not in _TURN_CALIBRATIONS
        return NS(stopped_reason='complete')
    args['travel']=travel
    assert navigate_hunt(initial,destination,**args) is initial
    assert len(attempts)==2


def test_turn_failure_hands_aggro_to_defense_without_replanning():
    initial,args=context(Vec3(0,0,0))
    destination=Vec3(40,0,0)
    args['nav'].find_path.return_value=[Vec3(0,0,0),destination]
    engaged=NS(player=NS(in_combat=True))
    args['fresh'].return_value=engaged
    args['travel'].return_value=NS(stopped_reason='Turn key did not rotate toward waypoint')
    assert navigate_hunt(initial,destination,**args) is engaged
    assert args['travel'].call_count==1


def test_repeated_failed_turn_defers_objective_not_fatal_navigation():
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    initial,args=context(Vec3(0,0,0))
    destination=Vec3(40,0,0)
    args['nav'].find_path.return_value=[Vec3(0,0,0),destination]
    args['fresh'].return_value=initial
    args['travel'].return_value=NS(stopped_reason='Turn key did not rotate toward waypoint')
    with pytest.raises(EncounterRouteUnavailable,match='retry budget exhausted'):
        navigate_hunt(initial,destination,**args)
    assert args['travel'].call_count==9


def test_turn_recovery_does_not_swallow_focus_loss():
    from wotlkbuddy.questing.hunt_navigation import travel_with_turn_recovery
    travel=Mock(side_effect=LiveControlError('Escape pressed or WoW lost focus'))
    with pytest.raises(LiveControlError,match='lost focus'):
        travel_with_turn_recovery(travel,[],keyboard=Mock())


@pytest.mark.parametrize('kind',['turn','movement','target'])
def test_typed_navigation_failure_replans_without_matching_text(kind):
    initial,args=context(Vec3(0,0,0))
    target=Vec3(40,0,0)
    args['nav'].find_path.return_value=[Vec3(0,0,0),target]
    args['fresh'].return_value=initial
    args['travel'].side_effect=[
        NS(stopped_reason='arbitrary diagnostic',interruption=kind),
        NS(stopped_reason='complete')]
    assert navigate_hunt(initial,target,**args) is initial
    assert args['nav'].find_path.call_count==2


def test_typed_report_preserves_failure_category_and_invalidates_turn_cache():
    from wotlkbuddy.live.control import TurnInterrupted
    from wotlkbuddy.live.world_travel import interruption_kind,report_needs_replan,_TURN_CALIBRATIONS
    key=Mock()
    _TURN_CALIBRATIONS[key]=('character',0,-1,3.04)
    kind=interruption_kind(TurnInterrupted('new wording'),key)
    assert kind=='turn'
    assert key not in _TURN_CALIBRATIONS
    assert report_needs_replan(NS(interruption=kind))
    assert not report_needs_replan(NS(interruption=interruption_kind(LiveControlError('focus lost'))))


def test_changed_pull_window_does_not_record_geographic_hazard():
    from wotlkbuddy.questing.threat_scan import _reject_corridor_pack
    from wotlkbuddy.questing.encounter import PullPlan
    driver=NS(dangerous_hunt_positions=[])
    player=NS(health=237,max_health=237)
    resources=NS(mana=673,max_mana=673)
    point=Vec3(10,0,0)
    plan=PullPlan(False,(NS(position=point),),'independent pull window changed; reobserve')
    with pytest.raises(LiveControlError,match='independent pull window changed'):
        _reject_corridor_pack(lambda _:None,driver,plan,player,resources,[point])
    assert driver.dangerous_hunt_positions==[]


def test_target_acquisition_failure_does_not_record_geographic_hazard():
    from wotlkbuddy.questing.threat_scan import acquire_travel_target
    driver=NS(dangerous_hunt_positions=[])
    state=NS(player=NS(target_guid='',in_combat=False))
    awareness=NS(acquire=lambda s,g,e:s)
    with pytest.raises(LiveControlError,match='could not acquire exact discovered hostile GUID'):
        acquire_travel_target(state,[(24.,'mob-guid',1554)],awareness=awareness,
            driver=driver,fresh=lambda s:s,max_targets=7,pack_positions=[Vec3(10,0,0)],
            log=lambda _:None,weak=False)
    assert driver.dangerous_hunt_positions==[]


def combat_target(entry=1554,*,in_range=True,dead=False,attackable=True,reaction=2):
    from wotlkbuddy.live.codec import CombatTarget
    return CombatTarget(entry,100,100,dead,attackable,in_range,reaction=reaction)


def corridor_attempt(selected):
    """Name acquisition that lands on the other same-name creature."""
    from wotlkbuddy.questing.threat_scan import acquire_travel_target
    driver=NS(dangerous_hunt_positions=[])
    messages=[]
    result=acquire_travel_target(NS(player=NS(target_guid='',in_combat=False)),
        [(24.,'scanned-guid',1554)],awareness=NS(acquire=lambda s,g,e:selected),
        driver=driver,fresh=lambda s:s,max_targets=7,pack_positions=[Vec3(10,0,0)],
        log=messages.append,weak=False)
    return result,driver,messages


def test_same_name_selection_pulls_the_verified_hostile_instead_of_stalling():
    """Two same-name mobs defeat exact GUID targeting for the whole pull."""
    selected=NS(player=NS(target_guid='sibling-guid',in_combat=False),
                combat_target=combat_target())
    (state,guid,entry),driver,messages=corridor_attempt(selected)
    assert state is selected
    assert (guid,entry)==('sibling-guid',1554)
    assert any('verified same-name corridor enemy 1554 sibling-guid' in m for m in messages)
    assert driver.dangerous_hunt_positions==[]


def test_same_name_selection_outside_cast_range_still_fails_closed():
    selected=NS(player=NS(target_guid='sibling-guid',in_combat=False),
                combat_target=combat_target(in_range=False))
    with pytest.raises(LiveControlError,match='could not acquire exact discovered hostile GUID'):
        corridor_attempt(selected)


def test_same_name_selection_of_an_unscanned_entry_still_fails_closed():
    selected=NS(player=NS(target_guid='sibling-guid',in_combat=False),
                combat_target=combat_target(entry=9999))
    with pytest.raises(LiveControlError,match='could not acquire exact discovered hostile GUID'):
        corridor_attempt(selected)
