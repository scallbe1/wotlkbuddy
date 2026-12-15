from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.elite_avoidance import patrol_description
from wotlkbuddy.questing.elite_threats import Zone
from wotlkbuddy.questing.encounter import Enemy,guard_pull
from wotlkbuddy.questing.gameobject_quests import clear_before_patrol
from wotlkbuddy.questing.threat_scan import corridor_pack_gate


def brute(guid,x,y=0,entry=1939):
    return Enemy(guid,entry,'Guard',Vec3(x,y,0),17,'normal',386)


class GuardTests(TestCase):
    def setUp(self):
        self.world=NS(position=Vec3(0,0,0),map_id=0)
        self.zone=Zone(75,0,0,25,'Thule Ravenclaw')
        self.state=NS(player=NS(level=20,health=392,max_health=392,in_combat=False,dead=False,target_guid='a'),
            resources=NS(mana=1096,max_mana=1096),combat_target=NS(entry_id=1939,attackable=True,
            dead=False,health=386,reaction=2),mage_supplies=NS(bandage_totals=(1,)),recent_kills=())
        self.driver=NS(assessing_travel_corridor=True,assess_pull=Mock(),scan_hostiles=Mock())

    def approve(self,*enemies):
        with patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=(self.zone,)):
            return guard_pull(self.state,enemies[0],enemies,(),self.driver,self.world,Mock())

    def test_two_brutes_and_five_distant_guards(self):
        pair=(brute('a',25),brute('b',27))
        distant=[brute(str(i),25,18+i) for i in range(5)]
        self.assertEqual(self.approve(*pair,*distant).enemies,pair)
        self.assertEqual(len(self.approve(pair[0],*distant).enemies),1)
        self.assertIsNone(self.approve(*pair,brute('third',24)))
        self.assertIsNone(self.approve(pair[0],brute('weaver',27,entry=1940)))
        self.state.mage_supplies=None
        self.assertIsNone(self.approve(*pair))

    def test_route_gate_prefers_isolated_over_pair(self):
        self.driver.clearing_before_patrol=True
        enemies=[brute('a',24),brute('b',26),brute('c',24,16)]
        candidates=[(e.position.distance_to(self.world.position),e.guid,e.entry) for e in enemies]
        best,count=corridor_pack_gate(candidates,[],awareness=Mock(),assess=Mock(),enemies=enemies,
            unknown=(),origin=self.world.position,crowd_limit=2,weak=False,driver=self.driver,
            pack_positions=[],detection_yards=35,player=self.state.player)
        self.assertEqual((count,best[0][1]),(1,'c'))

    def test_no_shot_into_elite_zone(self):
        self.zone=Zone(40,0,0,20,'Thule Ravenclaw')
        self.assertIsNone(self.approve(brute('a',25)))
        self.assertIn('Thule Ravenclaw',patrol_description(self.world.position,[self.zone]))

    @patch('wotlkbuddy.questing.gameobject_quests.can_clear',return_value=True)
    def test_only_retry_after_verified_kill(self,_):
        with patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=(self.zone,)):
            self.driver.scan_hostiles.side_effect=[NS(recent_kills=((1,'a','Guard'),)),self.state]
            def clear():
                return clear_before_patrol(self.state,self.world,Vec3(92,0,0),self.driver,Mock())
            self.assertTrue(clear())
            self.assertFalse(clear())
            self.assertFalse(self.driver.clearing_before_patrol)
            self.assertEqual(self.driver.scan_hostiles.call_args.args[2],(Vec3(12,0,0),))
