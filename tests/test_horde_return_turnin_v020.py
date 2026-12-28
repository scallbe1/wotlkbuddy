"""Offline checks for completed-quest return navigation + guarded hand-in."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.profile import QuestingProfile, OrderStep, QuestSpec
from wotlkbuddy.questing.return_turnin import return_and_turnin, turnin_destination
from wotlkbuddy.questing.worlddata import Spawn
from wotlkbuddy.live.codec import (ClientTelemetry, PlayerRecord, PlayerResources,
                                   QuestRecord, QuestObjective)
from wotlkbuddy.live.control import LiveControlError

SARVIS = Vec3(1843.32, 1639.9, 97.81)
START = Vec3(1941.59, 1571.22, 82.63)


def profile(*, turnin_xyz=SARVIS, pickup_xyz=SARVIS):
    return QuestingProfile(
        'Tirisfal', 'test.xml', (QuestSpec(364, 'The Mindless Ones', ()),),
        (), (
            OrderStep('pickup', 364, 'The Mindless Ones', 1569,
                      world_position=pickup_xyz, npc_name='Shadow Priest Sarvis'),
            OrderStep('turnin', 364, 'The Mindless Ones', 1569,
                      world_position=turnin_xyz, npc_name='Shadow Priest Sarvis'),
        ), .2, 2, ())


def snapshot(*, complete=True):
    p = PlayerRecord('Aarr', '0x000000000000025F', 1, 51, 51,
                     False, False, 0.5, 0.6, 2, 12, 'Deathknell', '', '')
    resources = PlayerResources(135, 135, 12, 16, 100, 0, 0, 'MAGE', 'Scourge')
    quest = QuestRecord(364, 2, complete, 'The Mindless Ones',
                        (QuestObjective(1, complete, 'monster', '8/8'),
                         QuestObjective(2, complete, 'monster', '8/8')))
    return ClientTelemetry(1, p, (quest,), resources=resources)


class FakeDriver:
    keyboard = None

    def __init__(self):
        self.keyboard = self

    def wow_is_foreground(self):
        return True

    def emergency_stop_requested(self):
        return False


class FakeDb:
    def __init__(self, positions=(SARVIS,)):
        self.positions = positions

    def find(self, entry, map_id, limit=100):
        assert entry == 1569 and map_id == 0
        return tuple(Spawn(entry, map_id, p.x, p.y, p.z)
                     for p in self.positions)


class FakeNav:
    def __init__(self):
        self.calls = 0

    def ping(self):
        return True

    def find_path(self, map_id, start, end):
        self.calls += 1
        return (start, end)

    def segment_clear(self, map_id, start, end):
        return True


class ReturnTests(unittest.TestCase):
    def runner(self, *, source=None, start=START, should_stop=False):
        p = source or profile()
        state = {'xyz': start, 'turnins': 0, 'travels': 0}
        nav = FakeNav()

        def position(snap):
            xyz = state['xyz']
            return (77, SimpleNamespace(map_id=0, player_guid=snap.player.guid,
                                        position=xyz, x=xyz.x, y=xyz.y, z=xyz.z,
                                        facing_rad=0))

        def travel(legs, **kwargs):
            state['travels'] += 1
            if should_stop:
                return SimpleNamespace(stopped_reason='Measured movement disagrees with client facing')
            state['xyz'] = SARVIS
            return SimpleNamespace(stopped_reason='complete')

        # Keep the actual turnin_profile_quest keyword-only signature.
        # A permissive **kwargs fake previously concealed the production
        # TypeError when navigation passed on_aggro/on_threat to turn-in.
        def turnin(profile, *, quest_id, capture, driver, character,
                   expected_guid, timeout, progress):
            state['turnins'] += 1
            self.assertEqual(quest_id, 364)
            self.assertEqual(expected_guid, '0x000000000000025F')
            self.assertEqual(character, 'Aarr')
            self.assertEqual(timeout, 10)
            return SimpleNamespace(status='turned_in')

        def run(complete=True):
            return return_and_turnin(
                profile=p, quest_id=364, pid=77,
                capture=lambda: snapshot(complete=complete),
                driver=FakeDriver(), nav=nav, spawns=FakeDb(),
                world_position=position, travel=travel, turnin=turnin)

        return state, nav, run

    def test_navmesh_return_then_verified_turnin(self):
        state, nav, run = self.runner()
        report = run()
        self.assertEqual(report.status, 'turned_in')
        self.assertEqual(state['travels'], 1)
        self.assertEqual(state['turnins'], 1)
        self.assertEqual(nav.calls, 1)

    def test_nearby_npc_skips_navigation(self):
        state, nav, run = self.runner(start=SARVIS)
        self.assertEqual(run().status, 'turned_in')
        self.assertEqual(state['travels'], 0)
        self.assertEqual(nav.calls, 0)
        self.assertEqual(state['turnins'], 1)

    def test_incomplete_quest_does_not_move_or_interact(self):
        state, nav, run = self.runner()
        with self.assertRaisesRegex(LiveControlError, 'not confirmed complete'):
            run(complete=False)
        self.assertEqual(state['travels'], 0)
        self.assertEqual(state['turnins'], 0)
        self.assertEqual(nav.calls, 0)

    def test_nav_stop_prevents_turnin(self):
        state, nav, run = self.runner(should_stop=True)
        with self.assertRaisesRegex(LiveControlError, 'navigation stopped'):
            run()
        self.assertEqual(state['turnins'], 0)

    def test_fallback_to_db_near_verified_pickup(self):
        step, dest = turnin_destination(
            profile(turnin_xyz=None), FakeDb(), 364, 0, START)
        self.assertEqual(step.npc_name, 'Shadow Priest Sarvis')
        self.assertEqual(dest, SARVIS)

    def test_ambiguous_spawn_without_source_coordinates_is_rejected(self):
        with self.assertRaisesRegex(LiveControlError, 'unambiguous'):
            turnin_destination(
                profile(turnin_xyz=None, pickup_xyz=None),
                FakeDb((SARVIS, Vec3(SARVIS.x+40, SARVIS.y, SARVIS.z))),
                364, 0, START)


if __name__ == '__main__':
    unittest.main()


def test_a_stop_for_a_quest_giver_is_a_pause_and_not_a_failed_hand_in():
    """Live 20261228-055726: he picked up Pixel's quest on the way and forgot whose hand-in he was on."""
    import pytest
    from wotlkbuddy.questing.return_turnin import DeliverySliceExpired, YIELDED
    here = SimpleNamespace(map_id=0, player_guid='0x000000000000025F', position=START, x=START.x, y=START.y,
                           z=START.z, facing_rad=0)
    with pytest.raises(DeliverySliceExpired, match='quest giver Pixel'):
        return_and_turnin(
            profile=profile(), quest_id=364, pid=77, capture=snapshot, driver=FakeDriver(), nav=FakeNav(),
            spawns=FakeDb(), world_position=lambda s: (77, here), log=lambda _: None,
            travel=lambda legs, **k: SimpleNamespace(stopped_reason='Stopped for quest giver Pixel; '+YIELDED))


def test_remote_delivery_uses_bounded_segments_and_turns_in_once():
    from wotlkbuddy.questing.return_turnin import delivery_legs
    from wotlkbuddy.live.world_travel import validate_nav_path
    far=Vec3(START.x+1200,START.y,START.z)
    route=validate_nav_path([START,far],START,far,max_distance=6000,max_step=18)
    assert len(delivery_legs(route))==3
    state={'xyz':START,'travel':0,'turnin':0}
    def position(s):
        v=state['xyz']
        return 77,SimpleNamespace(map_id=0,player_guid=s.player.guid,position=v,x=v.x,y=v.y,z=v.z)
    def travel(points,**kwargs):
        assert sum(a.distance_to(b) for a,b in zip(points,points[1:]))<=450.01
        assert kwargs['expected_quest_id']==364
        state['travel']+=1
        state['xyz']=points[-1]
        clock[0]+=400.          # live 20261228-144543: broken off twice at ten minutes, 280 yards short
        return SimpleNamespace(stopped_reason='complete')
    def handin(*args,**kwargs):
        assert state['xyz']==far
        state['turnin']+=1
        return SimpleNamespace(status='turned_in')
    clock=[0.]
    with patch('wotlkbuddy.questing.return_turnin.monotonic',lambda:clock[0]):
        result=return_and_turnin(profile=profile(turnin_xyz=far),quest_id=364,pid=77,
            capture=snapshot,driver=FakeDriver(),nav=FakeNav(),spawns=FakeDb((far,)),max_seconds=600,
            world_position=position,travel=travel,turnin=handin)
    assert result.status=='turned_in'
    assert state['travel']==3 and state['turnin']==1

def test_remote_delivery_rejects_uncorroborated_map_location():
    far=Vec3(START.x+1200,START.y,START.z)
    def position(s):
        return 77,SimpleNamespace(map_id=0,player_guid=s.player.guid,position=START,x=START.x,y=START.y,z=START.z)
    nav=FakeNav()
    with unittest.TestCase().assertRaisesRegex(LiveControlError,'not corroborated'):
        return_and_turnin(profile=profile(turnin_xyz=far),quest_id=364,pid=77,
            capture=snapshot,driver=FakeDriver(),nav=nav,spawns=FakeDb(),
            world_position=position)
    assert nav.calls==0


def test_delivery_replans_from_live_lower_terrain_after_height_mismatch():
    far=Vec3(START.x+1200,START.y,START.z)
    lower=Vec3(START.x+210,START.y,START.z-5.26)
    state={'xyz':START,'travel':0,'turnin':0,'starts':[]}
    class ReplanNav(FakeNav):
        def find_path(self,map_id,start,end):
            state['starts'].append(start)
            return super().find_path(map_id,start,end)
    def position(s):
        v=state['xyz']
        return 77,SimpleNamespace(map_id=0,player_guid=s.player.guid,position=v,x=v.x,y=v.y,z=v.z)
    def travel(points,**kwargs):
        state['travel']+=1
        if state['travel']==1:
            state['xyz']=lower
            return SimpleNamespace(stopped_reason='Waypoint 18 is on another height/floor: delta=-5.26y')
        assert points[0].distance_to(state['xyz'])<=3
        state['xyz']=points[-1]
        return SimpleNamespace(stopped_reason='complete')
    def handin(*args,**kwargs):
        assert state['xyz']==far
        state['turnin']+=1
        return SimpleNamespace(status='turned_in')
    result=return_and_turnin(profile=profile(turnin_xyz=far),quest_id=364,pid=77,
        capture=snapshot,driver=FakeDriver(),nav=ReplanNav(),spawns=FakeDb((far,)),
        world_position=position,travel=travel,turnin=handin)
    assert result.status=='turned_in'
    # The first plan (with the route planner's own queries) starts at START;
    # the replan starts from the measured lower terrain.
    assert state['starts'][0]==START and state['starts'][-1]==lower
    assert state['turnin']==1


def test_delivery_recovery_refuses_route_projected_to_old_floor():
    from wotlkbuddy.questing.return_turnin import fresh_delivery_route
    class WrongFloor(FakeNav):
        def find_path(self,map_id,start,end):
            return (Vec3(start.x,start.y,start.z+5.26),end)
    with unittest.TestCase().assertRaisesRegex(LiveControlError,'measured floor'):
        fresh_delivery_route(WrongFloor(),0,START,SARVIS)


def test_npc_service_replans_after_loot_displacement():
    from wotlkbuddy.questing.npc_visit import visit_npc
    state={'xyz':START,'paths':[],'target':False,'calls':0}
    displaced=Vec3(START.x-10,START.y,START.z)
    class Nav(FakeNav):
        def find_path(self,map_id,start,end):
            state['paths'].append((start,end))
            return super().find_path(map_id,start,end)
    class Driver(FakeDriver):
        def chat(self,command):
            assert command=='/targetexact Shadow Priest Sarvis'
            state['target']=True
    def capture():
        s=snapshot()
        if state['target']:
            return replace(s,player=replace(s.player,target_name='Shadow Priest Sarvis',
                target_guid='0xF130000621000001'))
        return s
    def position(s):
        v=state['xyz']
        return 77,SimpleNamespace(map_id=0,player_guid=s.player.guid,position=v,x=v.x,y=v.y,z=v.z)
    def travel(points,**kwargs):
        state['calls']+=1
        if state['calls']==1:
            state['xyz']=displaced
            return SimpleNamespace(stopped_reason='Threat scan changed player position; fresh Detour replan is required')
        assert points[0]==displaced
        state['xyz']=points[-1]
        return SimpleNamespace(stopped_reason='complete')
    visit_npc(npc_name='Shadow Priest Sarvis',npc_id=1569,pid=77,capture=capture,
        driver=Driver(),nav=Nav(),spawns=FakeDb(),world_position=position,travel=travel,sleep=lambda _:None)
    assert state['paths']==[(START,SARVIS),(displaced,SARVIS)]
    assert state['target']


def test_moving_receiver_uses_shared_live_acquisition_not_static_spawn(monkeypatch):
    from wotlkbuddy.questing import npc_patrol, npc_visit
    from wotlkbuddy.questing.profile import OrderStep, QuestSpec
    from types import SimpleNamespace as NS
    import pytest

    anchor=Vec3(2326.21,398.704,33.6667)
    live=Vec3(2354.95,441.351,33.3308)
    current=Vec3(live.x+2,live.y,live.z)
    p=QuestingProfile('Tirisfal','test.xml',(QuestSpec(5481,"Gordo's Task",()),),(),
        (OrderStep('turnin',5481,"Gordo's Task",10665,
                   world_position=anchor,npc_name='Junior Apothecary Holland'),),.2,2,())
    base=snapshot()
    quest=replace(base.quests[0],quest_id=5481,title="Gordo's Task")
    player=replace(base.player,target_name='Junior Apothecary Holland',target_guid='holland')
    frame=replace(base,player=player,quests=(quest,))
    opened=replace(frame,sequence=frame.sequence+1,dialog=NS(kind='gossip'))
    active=[frame]
    db=NS(patrol=lambda entry,map_id,dest:(anchor,live))
    mob=NS(entry=10665,guid='holland',health=10,position=live)
    driver=FakeDriver()
    driver.awareness=NS(read=lambda *args:[mob])
    def interact():
        active[0]=opened
        mob.position=Vec3(live.x+20,live.y,live.z)
    driver.interact=interact
    monkeypatch.setattr(npc_patrol,'creature_entry_from_guid',lambda _:10665)
    monkeypatch.setattr(npc_visit,'target_npc',lambda *a:pytest.fail('already verified target'))
    def position(s):
        return 77,NS(map_id=0,position=current,x=current.x,y=current.y,z=current.z)
    calls=[]
    def handin(*args,**kwargs):
        calls.append(kwargs['quest_id'])
        assert kwargs['capture']() is opened
        return NS(status='turned_in')
    result=return_and_turnin(profile=p,quest_id=5481,pid=77,capture=lambda:active[0],
        driver=driver,nav=FakeNav(),spawns=db,world_position=position,
        travel=lambda *a,**k:pytest.fail('must not walk to static spawn'),turnin=handin)
    assert result.status=='turned_in'
    assert calls==[5481]


def test_moving_receiver_search_refuses_disappearing_completed_quest(monkeypatch):
    from wotlkbuddy.questing import npc_visit
    import pytest
    frames=iter((snapshot(),snapshot(complete=False)))
    def acquire(**kwargs):
        kwargs['capture']()
        pytest.fail('must reject missing completion before any patrol input')
    monkeypatch.setattr(npc_visit,'visit_known_patrol',acquire)
    def position(s):
        return 77,SimpleNamespace(map_id=0,position=START,x=START.x,y=START.y,z=START.z)
    with pytest.raises(LiveControlError,match='Completed quest or verified player state changed'):
        return_and_turnin(profile=profile(),quest_id=364,pid=77,
            capture=lambda:next(frames),driver=FakeDriver(),nav=FakeNav(),spawns=FakeDb(),
            world_position=position,turnin=lambda *a,**k:pytest.fail('no reward input'))


def test_delivery_timeout_with_verified_progress_resumes_next_phase():
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    import pytest
    far=Vec3(START.x+1200,START.y,START.z)
    advanced=Vec3(START.x+300,START.y,START.z)
    state={'xyz':START,'timeout':True,'turnins':0}
    def position(s):
        v=state['xyz']
        return 77,SimpleNamespace(map_id=0,player_guid=s.player.guid,position=v,x=v.x,y=v.y,z=v.z)
    def travel(points,**kwargs):
        if state['timeout']:
            state['xyz']=advanced
            return SimpleNamespace(stopped_reason='World navigation time limit reached')
        state['xyz']=points[-1]
        return SimpleNamespace(stopped_reason='complete')
    def handin(*args,**kwargs):
        assert state['xyz']==far
        state['turnins']+=1
        return SimpleNamespace(status='turned_in')
    def run():
        return return_and_turnin(profile=profile(turnin_xyz=far),quest_id=364,pid=77,
            capture=snapshot,driver=FakeDriver(),nav=FakeNav(),spawns=FakeDb((far,)),
            world_position=position,travel=travel,turnin=handin)
    with pytest.raises(EncounterRouteUnavailable,match='verified progress'):
        run()
    assert state['turnins']==0 and state['xyz']==advanced
    state['timeout']=False
    assert run().status=='turned_in' and state['turnins']==1


def test_delivery_timeout_without_progress_or_with_focus_loss_does_not_yield():
    from wotlkbuddy.questing.return_turnin import travel_delivery_slice
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    import pytest
    def travel(*a,**k):
        raise LiveControlError('World navigation time limit reached')
    driver=FakeDriver()
    for xyz,focused in ((START,True),(SARVIS,False)):
        driver.wow_is_foreground=lambda:focused
        with pytest.raises(LiveControlError) as exc:
            travel_delivery_slice(travel,driver,START,SARVIS,lambda _:None,[START,SARVIS],
                sample=lambda:(snapshot(),SimpleNamespace(position=xyz)))
        assert not isinstance(exc.value,EncounterRouteUnavailable)


def test_delivery_timeout_exception_with_progress_is_recoverable():
    from wotlkbuddy.questing.return_turnin import travel_delivery_slice
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    import pytest
    def travel(*a,**k):
        raise LiveControlError('World navigation time limit reached')
    with pytest.raises(EncounterRouteUnavailable,match='verified progress'):
        travel_delivery_slice(travel,FakeDriver(),START,SARVIS,lambda _:None,[START,SARVIS],
            sample=lambda:(snapshot(),SimpleNamespace(position=SARVIS)))
