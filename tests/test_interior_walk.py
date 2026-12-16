"""Checks from the manual keep walk and the preceding automated run."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.defense import settle_late_hit,settle_previous_cast
from wotlkbuddy.questing.elite_threats import Zone
from wotlkbuddy.questing.encounter import Enemy,guard_pull
from wotlkbuddy.questing.gameobject_quests import object_route
from wotlkbuddy.questing.interior_routes import KEEP,demonstrated_passage,interior_trace,recorded_section
from wotlkbuddy.questing.recovery_rest import approaching_rest_threat
from wotlkbuddy.questing.resurrection_site import plan_rest_site


class InteriorWalk(TestCase):
    def setUp(self):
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

    def test_reject_wrong_floor_blocked_segment_and_room_entry(self):
        self.assertFalse(interior_trace(1,self.goal))
        self.assertFalse(interior_trace(0,Vec3(971.53,706.74,61.11)))
        self.nav.segment_clear.return_value=False
        self.assertIsNone(recorded_section(self.nav,self.world,self.goal,Mock(),Mock()))
        self.assertFalse(demonstrated_passage(self.zone,(KEEP[42],Vec3(1004,690,76))))
        self.assertFalse(demonstrated_passage(Zone(1003.79,690.01,76.38,26,'Patrol'),KEEP[42:48]))

    @patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=())
    def test_savage_pair_needs_nova_and_clear_patrol(self,_):
        a=Enemy('a',1942,'Guard',Vec3(964.77,692.94,59.74),18,'normal',417,'Undead')
        b=Enemy('b',1942,'Guard',Vec3(965.55,684.15,59.74),18,'normal',417,'Undead')
        state=NS(player=NS(level=21,health=407,max_health=407,in_combat=False,dead=False,target_guid='a'),
            resources=NS(class_token='MAGE',mana=1125,max_mana=1125),
            combat_target=NS(entry_id=1942,attackable=True,dead=False,health=417,reaction=2),
            mage_supplies=NS(bandage_totals=(20,)),action_spells=[NS(name='Frost Nova',usable=True,cooldown_ms=0)])
        def approve(*others):
            return guard_pull(state,a,(a,b,*others),(),NS(assessing_travel_corridor=True),self.world,Mock())
        self.assertEqual(approve().enemies,(a,b))
        self.assertIsNone(approve(Enemy('c',1939,'Patrol',Vec3(946,673,59.5),17,'normal',386)))
        state.action_spells[0].cooldown_ms=23000
        self.assertIsNone(approve())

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

    @patch('wotlkbuddy.navigation.realm_vmap.default_vmap_atlas')
    def test_recorded_stair_requires_cover_when_atlas_present(self,atlas):
        from wotlkbuddy.questing.elite_threats import separated_floor
        stairs=KEEP[36:44]
        self.assertTrue(demonstrated_passage(self.zone,stairs))
        for sight,allowed in ((False,True),(None,False),(True,False)):
            atlas.return_value.clear.return_value=sight
            self.assertEqual(separated_floor(self.zone,stairs,21),allowed)
