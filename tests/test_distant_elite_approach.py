from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import patrol_path_clear
from wotlkbuddy.questing.elite_threats import Zone
from wotlkbuddy.questing.gameobject_quests import approach_before_elite,object_waypoints


class DistantEliteTests(TestCase):
    def setUp(self):
        self.zone=Zone(1003.79,690.01,76.38,30,'Thule Ravenclaw')
        self.path=tuple(Vec3(x,692,54) for x in (890,906,922,938,954,970,986))
        self.log=Mock()

    def test_distant_crossing_does_not_block_first_two_legs(self):
        prefix=approach_before_elite(self.path,(self.zone,),20,self.log)
        self.assertEqual(prefix,self.path[:3])
        self.assertTrue(patrol_path_clear(prefix,(self.zone,)))
        self.assertFalse(patrol_path_clear(self.path,(self.zone,)))

    def test_near_crossing_still_goes_to_the_gate(self):
        close=self.path[-3:]
        self.assertEqual(approach_before_elite(close,(self.zone,),20,self.log),close)
        self.assertFalse(patrol_path_clear(close,(self.zone,)))

    def test_clear_route_is_never_shortened(self):
        safe=self.path[:-1]
        self.assertEqual(approach_before_elite(safe,(self.zone,),20,self.log),safe)

    def test_keep_destination_and_full_route_for_continuation(self):
        where=NS(map_id=0,position=self.path[0],x=890,y=692,z=54)
        driver=NS(scan_hostiles=Mock(),player_level=20)
        with patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=(self.zone,)):
            endpoint,route,legs=object_waypoints(self.path,where,self.path[-1],False,self.log,driver)
            self.assertEqual(endpoint,route[-1])
            self.assertNotEqual(legs[-1],route[-1])
            self.assertEqual(legs,self.path[:3])
            _,_,escape=object_waypoints(self.path,where,self.path[-1],True,self.log,driver)
            self.assertEqual(escape,route)

    def test_alternate_guard_needs_rest_then_full_assessment(self):
        from wotlkbuddy.questing.threat_scan import assess_alternate_guard
        from wotlkbuddy.live.control import LiveControlError
        driver=NS(forward_object_route=True,assess_pull=Mock())
        state=NS(player=NS(health=339,max_health=392,in_combat=False,dead=False),
                 resources=NS(mana=364,max_mana=1096),
                 combat_target=NS(entry_id=1939,attackable=True,dead=False,reaction=2,fireball_in_range=True))
        with self.assertRaisesRegex(LiveControlError,'resource-gated corridor pack'):
            assess_alternate_guard(state,driver,1,1939,self.log)
        state.player.health=392
        state.resources.mana=1096
        self.assertTrue(assess_alternate_guard(state,driver,1,1939,self.log))
        self.assertFalse(assess_alternate_guard(state,driver,2,1939,self.log))
        self.assertFalse(assess_alternate_guard(state,driver,1,1940,self.log))
        driver.assess_pull=None
        self.assertFalse(assess_alternate_guard(state,driver,1,1939,self.log))
