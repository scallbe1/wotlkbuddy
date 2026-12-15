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
