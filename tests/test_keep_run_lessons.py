"""Rest and late-hit checks from the first automated keep run."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.defense import settle_late_hit,settle_previous_cast

from wotlkbuddy.questing.recovery_rest import approaching_rest_threat
from wotlkbuddy.questing.resurrection_site import plan_rest_site


class KeepRunLessons(TestCase):
    def setUp(self):
        self.nav=NS(segment_clear=lambda *a:True,find_path=lambda _,a,b:(a,b))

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
