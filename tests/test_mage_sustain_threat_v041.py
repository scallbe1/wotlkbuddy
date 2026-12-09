"""Offline regression tests for Mage supplies and preemptive hostile scan."""
from dataclasses import replace
import unittest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.threat_scan import (
    distance_to_corridor, scan_and_clear_hostiles)
from wotlkbuddy.questing.sustain import maintain_mage_supplies
from wotlkbuddy.live.codec import (
    CombatTarget, MageBuffState, MageSupplies, parse_payload)
from wotlkbuddy.live.control import LiveControlError, SupplyInterrupted
from wotlkbuddy.live.world_position import WorldPosition
from test_horde_combat_v019 import snap
from test_live_world_travel import SimGame
from wotlkbuddy.live.world_travel import follow_world_path


GUID='0x000000000000025F'


class ExtensionTests(unittest.TestCase):
    def test_new_target_reaction_and_supplies(self):
        p=(b'P\tAarr\t'+GUID.encode()+
           b'\t4\t60\t60\t0\t0\t0.4\t0.6\t2\t12\tDeathknell\t\t\n')
        text=(p+b'T\t1919\t12\t12\t0\t1\t1\t0\t3\n'
                 b'X\t0\t1\t0\t5\t-1\t0\t0\t0\t1\t5350\n')
        state=parse_payload(text,4)
        self.assertEqual(state.combat_target.reaction,3)
        self.assertIs(state.combat_target.attacks_player,False)
        self.assertEqual(state.mage_supplies.water_count,5)
        self.assertEqual(state.mage_supplies.water_item_id,5350)

    def test_old_target_is_supported_but_missing_proactive_evidence(self):
        p=(b'P\tAarr\t'+GUID.encode()+
           b'\t4\t60\t60\t0\t0\t0.4\t0.6\t2\t12\tDeathknell\t\t\n')
        state=parse_payload(p+b'T\t1919\t12\t12\t0\t1\t1\n',2)
        self.assertIsNone(state.combat_target.reaction)
        self.assertIsNone(state.mage_supplies)

    def test_bandage_and_cloth_fields_parsed(self):
        p=(b'P\tAarr\t'+GUID.encode()+
           b'\t4\t60\t60\t0\t0\t0.4\t0.6\t2\t12\tDeathknell\t\t\n')
        state=parse_payload(p+b'X\t1\t1\t0\t5\t-1\t0\t0\t0\t1\t5350'
            b'\t-1\t0\t0\t0\t0\t6\t1251\t3\t12\n',2)
        self.assertEqual(state.mage_supplies.bandage_quantity,3)
        self.assertEqual(state.mage_supplies.bandage_item_id,1251)
        self.assertEqual((state.mage_supplies.bandage_bag,
                          state.mage_supplies.bandage_slot),(0,6))
        self.assertEqual(state.mage_supplies.cloth_count,12)

    def test_bandage_location_must_agree_with_count(self):
        p=(b'P\tAarr\t'+GUID.encode()+
           b'\t4\t60\t60\t0\t0\t0.4\t0.6\t2\t12\tDeathknell\t\t\n')
        with self.assertRaises(ValueError):
            parse_payload(p+b'X\t1\t1\t0\t5\t-1\t0\t0\t0\t1\t5350'
                b'\t-1\t0\t0\t0\t0\t6\t1251\t0\t12\n',2)

    def test_bad_supply_location_rejected(self):
        p=(b'P\tAarr\t'+GUID.encode()+
           b'\t4\t60\t60\t0\t0\t0.4\t0.6\t2\t12\tDeathknell\t\t\n')
        with self.assertRaises(ValueError):
            parse_payload(p+b'X\t1\t1\t2\t0\t-1\t1\t5349\t-1\t0\t0\n',2)


class FakeSupplies:
    def __init__(self,food_learnt=True):
        self.seq=0
        self.hp=40
        self.mana=55
        self.food=0
        self.water=0
        self.known_food=food_learnt
        self.commands=[]
        self.mage_supply_healing={}
    def wow_is_foreground(self): return True
    def emergency_stop_requested(self): return False
    def sleep(self,n): pass
    def chat(self,command):
        self.commands.append(command)
        if command=='/cast Conjure Water':
            self.water+=4
            self.mana-=10
        elif command=='/cast Conjure Food':
            self.food+=4
            self.mana-=10
        elif command=='/use 0 1':
            self.water-=1
            self.mana=90
        elif command=='/use 0 2':
            self.food-=1
            self.hp=55
    def capture(self):
        self.seq+=1
        state=snap()
        supplies=MageSupplies(self.known_food,True,self.food,self.water,
            0 if self.food else -1,2 if self.food else 0,
            5349 if self.food else 0,0 if self.water else -1,
            1 if self.water else 0,5350 if self.water else 0)
        return replace(state,sequence=self.seq,
            player=replace(state.player,guid=GUID,health=self.hp,max_health=60),
            resources=replace(state.resources,mana=self.mana,max_mana=100,
                              free_bag_slots=8,class_token='MAGE'),
            mage_supplies=supplies)
    def run(self):
        return maintain_mage_supplies(
            capture=self.capture,driver=self,sleep=self.sleep,
            reserve=4,max_conjures=2)


class SlowHealSupplies(FakeSupplies):
    """Food that heals over several frames, and a client refusing seconds.

    The real aura restores health over 24 seconds and the client rejects
    another portion while it runs, which is what made a re-entry wait on an
    input that could never land.
    """
    def __init__(self, heal_per_frame=6, aura_frames=8):
        super().__init__()
        self.hp=20
        self.mana=95
        self.food=2
        self.water=4
        self.heal_per_frame=heal_per_frame
        self.aura_frames=aura_frames
        self.aura_length=aura_frames
        self.portions_used=0
    def chat(self, command):
        if command=='/use 0 2':
            self.commands.append(command)
            if self.portions_used and self.aura_frames>0:
                return  # the client refuses a second portion while the aura runs
            self.portions_used+=1
            self.food-=1
            self.aura_frames=self.aura_length
            return
        super().chat(command)
    def capture(self):
        if self.portions_used and self.aura_frames>0 and self.hp<60:
            self.hp=min(60,self.hp+self.heal_per_frame)
            self.aura_frames-=1
        return FakeSupplies.capture(self)


class HealingWhileMovingTests(unittest.TestCase):
    def setUp(self):
        from wotlkbuddy.combat.mage_supplies import HEALING_WINDOW_SECONDS
        self.window=HEALING_WINDOW_SECONDS

    def eat(self, game):
        return maintain_mage_supplies(
            capture=game.capture,driver=game,sleep=game.sleep,
            health_goal=.90,mana_goal=.85,restock=False)

    def test_rising_food_aura_ends_the_waiting_loop_early(self):
        game=SlowHealSupplies()
        state=self.eat(game)
        self.assertEqual(game.commands.count('/use 0 2'),1)
        # He left while the meal was still healing him rather than standing for
        # the full duration: health is up, but still below the 90% goal.
        self.assertGreater(state.player.health,20)
        self.assertLess(state.player.health,54)

    def test_a_second_food_is_not_sent_while_the_meal_is_healing(self):
        game=SlowHealSupplies()
        self.eat(game)
        state=self.eat(game)
        self.assertEqual(game.commands.count('/use 0 2'),1)
        self.assertGreater(state.player.health,20)

    def test_a_finished_aura_allows_the_next_portion(self):
        game=SlowHealSupplies()
        self.eat(game)
        game.aura_frames=0
        record=game.mage_supply_healing[(GUID,'food')]
        game.mage_supply_healing[(GUID,'food')]=(record[0]-self.window-1,record[1])
        self.eat(game)
        self.assertEqual(game.commands.count('/use 0 2'),2)


class SupplyTests(unittest.TestCase):
    def test_verifiable_conjure_and_consume(self):
        game=FakeSupplies()
        state=game.run()
        self.assertIn('/cast Conjure Water',game.commands)
        self.assertIn('/cast Conjure Food',game.commands)
        self.assertIn('/use 0 1',game.commands)
        self.assertIn('/use 0 2',game.commands)
        # The default mana goal is 45%; food conjuration costs 10 mana.
        self.assertEqual(state.resources.mana,80)
        self.assertEqual(state.player.health,55)
        self.assertNotIn('/run UseItemByName(16333)',game.commands)

    def test_food_conjuration_does_not_leave_mana_below_requested_goal(self):
        game=FakeSupplies()
        state=maintain_mage_supplies(
            capture=game.capture,driver=game,sleep=game.sleep,
            reserve=4,max_conjures=2,mana_goal=.85)
        self.assertGreaterEqual(state.resources.mana,85)
        food_cast=game.commands.index('/cast Conjure Food')
        self.assertIn('/use 0 1',game.commands[food_cast+1:])
        self.assertEqual(game.commands.count('/cast Conjure Food'),2)

    def test_unlearned_food_never_conjured(self):
        game=FakeSupplies(food_learnt=False)
        game.run()
        self.assertNotIn('/cast Conjure Food',game.commands)


class DelayedWater(FakeSupplies):
    def __init__(self,mode):
        super().__init__(food_learnt=False)
        self.water=5
        self.mana=81
        self.mode=mode
        self.use_seq=None

    def chat(self,command):
        self.commands.append(command)
        if command=='/use 0 1':
            self.use_seq=self.seq

    def capture(self):
        if self.use_seq is not None and self.seq-self.use_seq>=4:
            if self.mode=='delayed':
                self.water=4
                self.mana=96
            elif self.mode=='natural':
                self.mana=96
        return super().capture()


class WaterConfirmationTests(unittest.TestCase):
    def test_delayed_bag_decrement_does_not_interrupt_quest(self):
        game=DelayedWater('delayed')
        state=maintain_mage_supplies(capture=game.capture,driver=game,sleep=game.sleep,
            mana_goal=.95,health_goal=0,restock=False)
        self.assertGreaterEqual(state.resources.mana,95)
        self.assertEqual(game.commands,['/use 0 1'])

    def test_natural_regen_can_satisfy_goal_without_duplicate_use(self):
        game=DelayedWater('natural')
        state=maintain_mage_supplies(capture=game.capture,driver=game,sleep=game.sleep,
            mana_goal=.95,health_goal=0,restock=False)
        self.assertGreaterEqual(state.resources.mana,95)
        self.assertEqual(game.commands,['/use 0 1'])

    def test_unconfirmed_consumption_without_resource_recovery_remains_bounded(self):
        game=DelayedWater('never')
        with self.assertRaisesRegex(SupplyInterrupted,'refusing additional /use'):
            maintain_mage_supplies(capture=game.capture,driver=game,sleep=game.sleep,
                mana_goal=.95,health_goal=0,restock=False)
        self.assertEqual(game.commands,['/use 0 1'])
        self.assertLess(game.seq,100)


class FakeThreat:
    def __init__(self,mobs):
        # (entry, x, y, reaction)
        self.mobs=mobs
        self.index=-1
        self.seq=0
        self.commands=[]
        self.dead=set()
        self.cast_count=0
    def wow_is_foreground(self): return True
    def emergency_stop_requested(self): return False
    def sleep(self,n): pass
    def chat(self,command):
        self.commands.append(command)
        if command=='/targetenemy':
            self.index=(self.index+1)%len(self.mobs)
        elif command=='/cleartarget':
            self.index=-1
        elif command=='/cast Fireball':
            self.cast_count+=1
            self.dead.add(self.index)
    def capture(self):
        self.seq+=1
        state=snap()
        player=replace(state.player,guid=GUID,health=60,max_health=60)
        if self.index>=0:
            entry,*_=self.mobs[self.index]
            unit_guid=f'0xF130{entry:06X}{self.index+1:06X}'
            player=replace(player,target_guid=unit_guid)
            target=CombatTarget(entry,0 if self.index in self.dead else 35,35,
                                self.index in self.dead,True,True,
                                False,self.mobs[self.index][3])
        else:
            target=CombatTarget(0,0,0,False,False,None)
        return replace(state,sequence=self.seq,player=player,
             resources=replace(state.resources,mana=100,max_mana=100,
                               class_token='MAGE'),
             combat_target=target,
             mage_buffs=MageBuffState(True,True,True,True,True))
    def target_position(self,state):
        index=int(state.player.target_guid[-6:],16)-1
        _,x,y,_=self.mobs[index]
        return Vec3(x,y,0)
    def run(self):
        return scan_and_clear_hostiles(
            initial=self.capture(),
            player_position=WorldPosition(GUID,0,0.,0.,0.,0.,25),
            path_ahead=(Vec3(10,0,0),Vec3(30,0,0)),
            capture=self.capture,driver=self,
            target_position=self.target_position,sleep=self.sleep)


class ThreatTests(unittest.TestCase):
    def test_corridor_distance_only_checks_actual_future_path(self):
        self.assertAlmostEqual(distance_to_corridor(
            Vec3(15,2,0),Vec3(0,0,0),(Vec3(30,0,0),)),2)
        self.assertGreater(distance_to_corridor(
            Vec3(0,20,0),Vec3(0,0,0),(Vec3(30,0,0),)),12)

    def test_preemptively_kills_red_mob_not_neutral_or_off_path(self):
        game=FakeThreat([(1919,15,0,3),(1501,16,0,4),(1504,0,22,3)])
        state=game.run()
        self.assertEqual(game.cast_count,1)
        self.assertEqual(game.dead,{0})
        self.assertFalse(state.player.in_combat)

    def test_stops_on_crowded_corridor_before_pulling(self):
        game=FakeThreat([(1919,15,0,3),(1501,16,1,2),(1504,18,3,3)])
        with self.assertRaisesRegex(LiveControlError,'possible pack'):
            game.run()
        self.assertEqual(game.cast_count,0)

    def test_neutral_mobs_never_pulled(self):
        game=FakeThreat([(1919,15,0,4)])
        game.run()
        self.assertEqual(game.cast_count,0)


class WorldTravelScanTests(unittest.TestCase):
    def test_scans_at_start_and_along_route(self):
        game=SimGame()
        checks=[]
        def proactive(state,position,upcoming):
            checks.append((position.x,position.y,len(upcoming)))
            return state
        route=[Vec3(12,18,140),Vec3(30,18,140),Vec3(42,18,140)]
        result=follow_world_path(
            route,sample=game.sample,keyboard=game,
            stop_requested=game.emergency_stop_requested,
            now=lambda:game.time,sleep=game.sleep,
            on_threat=proactive)
        self.assertEqual(result.stopped_reason,'complete',result)
        self.assertGreaterEqual(len(checks),2)
        self.assertTrue(checks[0][2]>0)


if __name__=='__main__':
    unittest.main()
