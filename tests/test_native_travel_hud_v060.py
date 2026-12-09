"""The native Action HUD names the sourced Detour destination across pauses."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import sys

import pytest

from wotlkbuddy.questing.interaction import (
    KeyboardQuestInput, navigate_with_status)
from wotlkbuddy.live.capture import capture_monitor
from wotlkbuddy.live.codec import TelemetryError


def driver():
    d=KeyboardQuestInput.__new__(KeyboardQuestInput)
    keys=[]
    d._tap=lambda key, shifted=False, **kwargs: keys.append((key,shifted))
    return d,keys


def test_npc_and_enemies_travel_labels_use_allowlisted_slash_commands():
    d,keys=driver()
    for kind,name in (
        ('enemies',None), ('npc','Executor Arren'),
        ('npc','Isabella'), ('corpse',None), ('firing',None),
        ('clear',None),
    ):
        keys.clear()
        d.set_navigation_status(kind,name)
        assert keys, (kind,name)
    for invalid in (
        ('npc','Executor Arren;print(1)'),
        ('npc','/run CallCompanion()'),
        ('npc','A'*65),
        ('npc',''),
        ('enemies','Untrusted text'),
        ('unknown',None),
    ):
        keys.clear()
        with pytest.raises(ValueError):
            d.set_navigation_status(*invalid)
        assert keys==[]
    keys.clear()
    d.native_hud_enabled=False
    d.set_navigation_status('enemies')
    assert keys==[], '--no-hud must not type a destination slash'
    d.native_hud_enabled=True
    for command in (
        '/wbttravel enemies;print(1)',
        '/wbttravel npc Executor Arren\n/run CastSpellByName("Fireball")',
    ):
        with pytest.raises(ValueError):
            d.chat(command)


class DisplayDriver:
    def __init__(self):
        self.calls=[]
        self.focus=True
        self.stop=False
    def set_navigation_status(self,kind,target=None):
        self.calls.append((kind,target))
    def wow_is_foreground(self):
        return self.focus
    def emergency_stop_requested(self):
        return self.stop


def test_travel_status_remains_during_scans_and_clears_on_arrival():
    d=DisplayDriver()
    def simulated_detour():
        assert d.calls==[('enemies',None)]
        # Multiple route legs and scans do not reset the visible destination.
        return SimpleNamespace(stopped_reason='complete')
    result=navigate_with_status(d,'enemies',simulated_detour)
    assert result.stopped_reason=='complete'
    assert d.calls==[('enemies',None),('clear',None)]


def test_named_npc_status_clears_on_navigation_error():
    d=DisplayDriver()
    def fail():
        assert d.calls==[('npc','Executor Arren')]
        raise RuntimeError('Detour stopped')
    with pytest.raises(RuntimeError,match='Detour stopped'):
        navigate_with_status(d,'npc',fail,target='Executor Arren')
    assert d.calls==[('npc','Executor Arren'),('clear',None)]


def test_focus_loss_prevents_extra_hud_input():
    d=DisplayDriver()
    def fail():
        d.focus=False
        raise RuntimeError('WoW foreground lost')
    with pytest.raises(RuntimeError):
        navigate_with_status(d,'enemies',fail)
    assert d.calls==[('enemies',None)]


def test_controller_uses_real_destination_status_only_during_detour():
    root=Path(__file__).resolve().parents[1]
    code=lambda p:(root/p).read_text(encoding='utf-8')
    combat=code('src/wotlkbuddy/questing/combat.py')
    npc=code('src/wotlkbuddy/questing/npc_visit.py')
    turn=code('src/wotlkbuddy/questing/return_turnin.py')
    def assert_navigation_wrapper(source, kind, target=None, callback_name=None):
        tree = ast.parse(source)
        for call in ast.walk(tree):
            if not (isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Name)
                    and call.func.id == 'navigate_with_status'
                    and len(call.args) >= 3
                    and ast.unparse(call.args[0]) == 'driver'
                    and isinstance(call.args[1], ast.Constant)
                    and call.args[1].value == kind):
                continue
            if target is not None:
                assert any(kw.arg == 'target' and ast.unparse(kw.value) == target
                           for kw in call.keywords)
            callback = call.args[2]
            if callback_name is not None and not (isinstance(callback, ast.Name) and callback.id == callback_name):
                continue
            if isinstance(callback, ast.Name):
                bodies = [node for node in ast.walk(tree)
                          if isinstance(node, ast.FunctionDef)
                          and node.name == callback.id]
            else:
                bodies = [callback]
            # Follow the NPC wrapper's explicit travel delegation, rather
            # than requiring the injected travel call to be lexically nested.
            def calls_named(nodes, name):
                return [node for body in nodes for node in ast.walk(body)
                        if isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name)
                        and node.func.id == name]
            if kind == 'npc' and target == 'npc_name':
                # The patrol wrapper is covered by the behavioural test below.
                # Inspect the stationary route wrapper separately, following
                # its callback through run_npc_leg to the actual visit routine.
                if isinstance(callback, ast.Name) and callback.id == 'acquire':
                    continue
                if isinstance(callback, ast.Name) and callback.id == 'execute_visit':
                    delegations = [node for node in ast.walk(tree)
                        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id == 'run_npc_leg']
                    assert any(len(node.args)==3 and ast.unparse(node.args[2])=='execute_visit'
                               for node in delegations)
                delegated = calls_named(bodies, 'walk_npc_path')
                assert delegated
                assert any(kw.arg == 'travel' and ast.unparse(kw.value) == 'travel'
                           for node in delegated for kw in node.keywords)
                bodies = [node for node in tree.body
                          if isinstance(node, ast.FunctionDef)
                          and node.name == 'walk_npc_path']
                assert len(bodies) == 1
            if kind == 'npc' and target == 'step.npc_name' and callback_name == 'execute':
                # Elevator delivery delegates to the shared transport controller.
                # Follow its injected walk callback to the actual NPC follower.
                rides = calls_named(bodies, 'walk_with_elevator')
                assert len(rides) == 1
                assert any(kw.arg == 'walk' and ast.unparse(kw.value) == 'walk'
                           for kw in rides[0].keywords)
                delivery = [node for node in tree.body
                            if isinstance(node, ast.FunctionDef) and node.name == 'elevator_delivery']
                assert len(delivery) == 1
                walks = [node for node in delivery[0].body
                         if isinstance(node, ast.FunctionDef) and node.name == 'walk']
                assert len(walks) == 1
                delegated = calls_named(walks, 'walk_npc_path')
                assert len(delegated) == 1
                assert any(kw.arg == 'travel' and ast.unparse(kw.value) == 'travel'
                           for kw in delegated[0].keywords)
                bodies = [node for node in ast.parse(npc).body
                          if isinstance(node, ast.FunctionDef) and node.name == 'walk_npc_path']
                assert len(bodies) == 1
            elif kind == 'npc' and target == 'step.npc_name':
                # Delivery now delegates through a timeout-aware travel
                # adapter. Verify the HUD-wrapped callback passes the injected
                # travel function, and follow that adapter to the actual call.
                delegated = calls_named(bodies, 'travel_delivery_slice')
                assert any(node.args and ast.unparse(node.args[0]) == 'travel'
                           for node in delegated)
                bodies = [node for node in tree.body
                          if isinstance(node, ast.FunctionDef)
                          and node.name == 'travel_delivery_slice']
                assert len(bodies) == 1
            if kind == 'enemies':
                # Hunt travel now delegates via the turn-recovery adapter.
                # Require the original injected travel callback to remain
                # inside the HUD scope, and verify the adapter actually calls it.
                delegated = calls_named(bodies, 'travel_with_turn_recovery')
                assert len(delegated) == 1
                assert ast.unparse(delegated[0].args[0]) == 'travel'
                bodies = [node for node in tree.body
                          if isinstance(node, ast.FunctionDef)
                          and node.name == 'travel_with_turn_recovery']
                assert len(bodies) == 1
            assert calls_named(bodies, 'travel')
            return
        pytest.fail(f'No navigation status wrapper for {kind}: {target}')

    hunt_navigation=code('src/wotlkbuddy/questing/hunt_navigation.py')
    assert_navigation_wrapper(hunt_navigation, 'enemies')
    # Follow the production delegation through the session wiring to the
    # service that owns the actual HUD-wrapped Detour call.
    hunt_session=code('src/wotlkbuddy/questing/hunt_session.py')
    def assert_calls(source, name):
        assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                   and node.func.id == name for node in ast.walk(ast.parse(source)))
    assert_calls(combat, 'wire_hunt_services')
    assert_calls(hunt_session, 'navigate_hunt')
    assert_navigation_wrapper(npc, 'npc', 'npc_name')
    assert_navigation_wrapper(turn, 'npc', 'step.npc_name', 'execute_delivery')
    assert_navigation_wrapper(turn, 'npc', 'step.npc_name', 'execute')
    addon=code('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua')
    assert addon.index("elseif travelActionLabel(hudTravelKind") < addon.index(
        "elseif GetUnitSpeed and")
    assert addon.index("elseif travelActionLabel(hudTravelKind") < addon.index(
        "elseif hudPhase == 'hunt'")
    assert "hudTravelKind, hudTravelName = '', ''" in addon


MISSING='Telemetry marker not visible; keep WoW unobstructed'


class FakeScreen:
    monitors=[{'left':0,'top':0,'width':1,'height':1}]
    def __init__(self):
        self.calls=0
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def grab(self,monitor):
        self.calls+=1
        return SimpleNamespace(raw=b'\x00\x00\x00\xff',width=1,height=1)


def test_one_missing_marker_is_retried_with_fresh_screenshot():
    fake=FakeScreen()
    result=object()
    delays=[]
    with patch.dict(sys.modules,{'mss':SimpleNamespace(mss=lambda:fake)}), \
         patch('wotlkbuddy.live.capture.decode_bgra_frame',
               side_effect=[TelemetryError(MISSING),result]) as decode:
        assert capture_monitor(sleep=delays.append) is result
    assert decode.call_count==2
    assert fake.calls==2
    assert delays==[.12]


def test_persistent_marker_dropout_fails_without_stale_telemetry():
    fake=FakeScreen()
    with patch.dict(sys.modules,{'mss':SimpleNamespace(mss=lambda:fake)}), \
         patch('wotlkbuddy.live.capture.decode_bgra_frame',
               side_effect=TelemetryError(MISSING)):
        with pytest.raises(TelemetryError,match='3 consecutive frames'):
            capture_monitor(sleep=lambda _:None)
    assert fake.calls==3


def test_real_corrupt_checksum_is_never_silently_retried():
    fake=FakeScreen()
    with patch.dict(sys.modules,{'mss':SimpleNamespace(mss=lambda:fake)}), \
         patch('wotlkbuddy.live.capture.decode_bgra_frame',
               side_effect=TelemetryError('Telemetry marker found but no valid checksum')):
        with pytest.raises(TelemetryError,match='checksum'):
            capture_monitor(sleep=lambda _:None)
    assert fake.calls==1

def test_navigation_distance_uses_real_position_and_respects_no_hud():
    from wotlkbuddy.game.types import Vec3
    d,keys=driver()
    commands=[]
    d.chat=commands.append
    d.set_navigation_distance(Vec3(3,4,12),Vec3(0,0,0))
    assert commands==['/wbtcoords 3 4 12 13']
    d.native_hud_enabled=False
    d.set_navigation_distance(Vec3(3,4,12),Vec3(0,0,0))
    assert len(commands)==1

def test_bounded_bag_and_distance_commands():
    d,keys=driver()
    d.chat('/wbtbag 0 5 5571 1 0')
    d.chat('/wbtcoords 2157 657 35 555')
    for invalid in ('/wbtbag 0 5 5571 5 0','/wbtbag 0 37 5571 1 0',
                    '/wbtcoords 2157 657 35 -5','/wbtbag 0 5 5571 1 0;print(1)'):
        with pytest.raises(ValueError):
            d.chat(invalid)


@pytest.mark.parametrize('kind', ['detour','retreat'])
def test_hunt_tactical_context_preserves_scoped_travel_wrapper(kind):
    d=DisplayDriver()
    d.hunt_travel_kind=kind
    def travel():
        assert d.calls==[(kind,None)]
        return 'complete'
    assert navigate_with_status(d,'enemies',travel)=='complete'
    assert d.calls==[(kind,None),('clear',None)]


def test_patrol_replans_do_not_emit_coordinate_chat():
    from wotlkbuddy.questing.npc_visit import walk_npc_path,run_patrol_with_status
    from wotlkbuddy.game.types import Vec3
    d=DisplayDriver()
    d.set_navigation_destination=Mock()
    d.set_navigation_distance=Mock()
    d.scan_hostiles=Mock()
    calls=[]
    def travel(path,**kwargs):
        calls.append(kwargs)
        assert kwargs['destination_status'] is None
        assert kwargs['distance_status'] is None
        return 'complete'
    def acquire():
        for mode in (True,'chase_open',False):
            walk_npc_path([Vec3(0,0,0),Vec3(10,0,0)],90,travel=travel,
                sample=Mock(),driver=d,nav=Mock(),map_id=0,log=Mock(),npc_id=10665,
                patrol_watch=mode,patrol_leg=True)
        assert d.calls==[('npc','Holland')]
        return 'window'
    assert run_patrol_with_status(d,'Holland',acquire)=='window'
    assert d.calls==[('npc','Holland'),('clear',None)]
    assert len(calls)==3
    assert all(call['on_threat'] is not None for call in calls)


def test_phase_and_goal_are_one_bounded_command():
    d,keys=driver()
    d.chat('/wbtstatus hunt 427')
    assert keys
    for invalid in ('/wbtstatus unknown 427','/wbtstatus hunt 1000000',
                    '/wbtstatus hunt 427;print(1)'):
        with pytest.raises(ValueError):
            d.chat(invalid)
    sent=[]
    d.chat=sent.append
    d.set_phase_status('hunt',427)
    assert sent==['/wbtstatus hunt 427']


def test_navigation_distance_coalesces_unchanged_and_small_updates(monkeypatch):
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import interaction
    d,_=driver()
    d.chat=Mock()
    clock=[1.]
    monkeypatch.setattr(interaction,'monotonic',lambda:clock[0])
    goal=Vec3(100,0,0)
    d.set_navigation_distance(goal,Vec3(0,0,0))
    clock[0]=1.2
    d.set_navigation_distance(goal,Vec3(2,0,0))
    d.set_navigation_destination(goal)
    clock[0]=3.
    d.set_navigation_distance(goal,Vec3(10,0,0))
    d.set_navigation_distance(goal,Vec3(99,0,0))
    assert [c.args[0] for c in d.chat.call_args_list]==[
        '/wbtcoords 100 0 0 100','/wbtcoords 100 0 0 90','/wbtcoords 100 0 0 1']
    d.set_navigation_status('clear')
    d.set_navigation_destination(goal)
    assert d.chat.call_args.args[0]=='/wbtcoords 100 0 0'
