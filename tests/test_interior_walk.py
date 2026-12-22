"""Checks from the manual keep walk and the preceding automated run."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.defense import settle_late_hit,settle_previous_cast
from wotlkbuddy.questing.elite_threats import Zone

from wotlkbuddy.questing.gameobject_quests import object_route
from wotlkbuddy.questing.interior_routes import KEEP,demonstrated_passage,interior_trace,recorded_section
from wotlkbuddy.questing.recovery_rest import approaching_rest_threat
from wotlkbuddy.questing.resurrection_site import plan_rest_site


def fresh_walls():
    from wotlkbuddy.questing import sight
    sight._sight.cache_clear()
    sight._shot.cache_clear()
    sight._unreadable.clear()


class InteriorWalk(TestCase):
    def setUp(self):
        self.addCleanup(fresh_walls)
        self.goal=Vec3(971.9,704.9,85)
        self.world=NS(map_id=0,position=KEEP[0],z=KEEP[0].z)
        self.nav=NS(segment_clear=Mock(return_value=True),find_path=lambda _,a,b:(a,b))
        self.zone=Zone(1003.79,690.01,76.38,26,'Fixed',0)

    def test_walk_all_floors_even_when_goal_gets_farther(self):
        trace=interior_trace(0,self.goal)
        for _ in range(10):
            target,section,path=object_route(self.nav,self.world,self.goal,None,trace,Mock(),Mock())
            self.assertTrue(section)
            self.assertEqual(target,path[-1])
            self.assertTrue(demonstrated_passage(self.zone,path))
            self.world.position=path[-1]
            self.world.z=path[-1].z
            if path[-1]==KEEP[-1]:
                break
        self.assertEqual(self.world.position,KEEP[-1])
        self.assertGreater(self.world.z-KEEP[0].z,24)
        self.assertEqual(self.nav.segment_clear.call_count,len(KEEP)-1)

    def test_keep_gate_step_onto_the_walk_is_trusted(self):
        # Live 20261221 (level 20): the ray from (941.8, 687.2) through the
        # keep gate is blocked; 8 yards from the start of the operator's walk.
        self.nav.segment_clear.return_value=False
        self.world.position=Vec3(941.76,687.15,59.28)
        logs=[]
        with patch('wotlkbuddy.questing.recorded_corridors.connector',
                   return_value=[self.world.position,Vec3(945.26,688.92,59.51),KEEP[0]]):
            path=recorded_section(self.nav,self.world,self.goal,Mock(),logs.append)
        self.assertIsNotNone(path)
        self.assertTrue(any('the recorded walk goes through here' in line for line in logs))

    def test_reject_wrong_floor_blocked_segment_and_room_entry(self):
        self.assertFalse(interior_trace(1,self.goal))
        self.assertFalse(interior_trace(0,Vec3(971.53,706.74,61.11)))
        self.nav.segment_clear.return_value=False
        # The operator 20261221: a blocked navmesh ray on his own walk does not refuse it.
        self.assertIsNotNone(recorded_section(self.nav,self.world,self.goal,Mock(),Mock()))
        # A blocked step onto the walk from farther than 12 yards still does.
        self.world.position=Vec3(KEEP[0].x-20,KEEP[0].y,KEEP[0].z)
        with patch('wotlkbuddy.questing.recorded_corridors.connector',
                   return_value=[self.world.position,Vec3(KEEP[0].x-10,KEEP[0].y,KEEP[0].z),KEEP[0]]):
            self.assertIsNone(recorded_section(self.nav,self.world,self.goal,Mock(),Mock()))
        self.world.position=KEEP[0]
        self.assertFalse(demonstrated_passage(self.zone,(KEEP[42],Vec3(1004,690,76))))
        self.assertFalse(demonstrated_passage(Zone(1003.79,690.01,76.38,26,'Patrol'),KEEP[42:48]))


    @patch('wotlkbuddy.questing.resurrection_site.water_check',return_value=lambda p:False)
    def test_short_recovery_only_for_closing_or_immediate_threats(self,_):
        origin=Vec3(0,0,0)
        enemy=Vec3(21,0,0)
        self.assertFalse(approaching_rest_threat(origin,[enemy],[enemy]))
        self.assertFalse(approaching_rest_threat(origin,[enemy],[Vec3(23,0,0)]))
        self.assertTrue(approaching_rest_threat(origin,[Vec3(23,0,0)],[enemy]))
        self.nav.nearest_point=lambda _,p:Vec3(p.x,p.y,0)
        path=plan_rest_site(self.nav,0,origin,[enemy],short=True)
        self.assertLessEqual(path[-1].distance_to(origin),8.1)
        self.assertGreaterEqual(path[-1].distance_to(enemy),26)

    def test_late_projectile_breaks_miss_streak(self):
        state=NS(player=NS(in_combat=True,target_guid='a'),combat_target=NS(entry_id=1939,health=284,dead=False))
        pending=('a',1939,284,'Frostbolt')
        def hit(s,delay):
            s.combat_target.health=209
            return s
        result=settle_late_hit(state,pending,1,hit)
        self.assertEqual(settle_previous_cast(result,pending,1,log=Mock()),0)

    def test_late_hit_window_only_before_second_miss(self):
        state=NS(player=NS(in_combat=True,target_guid='a'),combat_target=NS(entry_id=1939,health=284,dead=False))
        pending=('a',1939,284,'Frostbolt')
        fresh=Mock(return_value=state)
        settle_late_hit(state,pending,0,fresh)
        fresh.assert_not_called()
        settle_late_hit(state,pending,1,fresh)
        self.assertEqual(fresh.call_count,5)

    @patch('wotlkbuddy.questing.sight.wall_atlas')
    def test_recorded_stair_requires_cover_when_atlas_present(self,atlas):
        from wotlkbuddy.questing.elite_threats import separated_floor
        stairs=KEEP[36:44]
        self.assertTrue(demonstrated_passage(self.zone,stairs))
        for sight,allowed in ((False,True),(None,False),(True,False)):
            fresh_walls()
            atlas.return_value.clear.return_value=sight
            self.assertEqual(separated_floor(self.zone,stairs,21),allowed)
