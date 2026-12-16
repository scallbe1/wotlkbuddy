from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch

from wotlkbuddy.combat.blizzard import ready_blizzard
from wotlkbuddy.combat.mage_hotbar import eligible_mage_actions
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import _parse_blizzard_slot,TelemetryError
from wotlkbuddy.questing.knowledge_audit import _hotbar_line
from wotlkbuddy.questing.ranged_spacing import firing_step,make_range
from wotlkbuddy.questing.pull_windows import across_opening,distant_floor
from wotlkbuddy.questing.threat_scan import entrance_guard_order,reject_blocked_caster_route
from wotlkbuddy.live.control import LiveControlError


def guard(g,x,y=0,z=0):
    return NS(guid=g,entry=1939,level=17,health=386,name='Guard',classification='normal',position=Vec3(x,y,z))


class Spacing(TestCase):
    origin=Vec3(0,0,0)

    def test_blizzard_outside_digit_keys_is_audited_but_never_pressed(self):
        slot=_parse_blizzard_slot(['BX','11'],None)
        bar=tuple((i,'spell',1,name) for i,name in enumerate(eligible_mage_actions(21),1) if name!='Blizzard')
        s=NS(visible_hotbar=bar,blizzard_bar_slot=slot,player=NS(level=21))
        self.assertIn('10/10',_hotbar_line(s))
        self.assertIn('slot 11',_hotbar_line(s))
        for value,prior in [('0',None),('121',None),('11',slot),('bad',None)]:
            with self.assertRaises(TelemetryError):
                _parse_blizzard_slot(['BX',value],prior)
        self.assertIsNone(ready_blizzard(s))

    def test_crossing_and_incoming_patrol(self):
        primary=guard('target',28)
        self.assertTrue(across_opening(guard('p',-8,22),guard('p',-7,22),self.origin,primary))
        self.assertFalse(across_opening(guard('p',-22),guard('p',-21),self.origin,primary))
        self.assertTrue(distant_floor(guard('other',26,0,15),self.origin,primary))
        self.assertFalse(distant_floor(guard('stairs',26,0,7),self.origin,primary))

    def test_prefer_isolated_ranged_target(self):
        mobs=[guard('a',25),guard('b',27),guard('c',-30)]
        candidates=[(abs(m.position.x),m.guid,m.entry) for m in mobs]
        ordered=entrance_guard_order(NS(forward_object_route=True),candidates,mobs,self.origin,())
        self.assertEqual(ordered[0][1],'c')

    def test_no_backstep_into_rear_patrol(self):
        self.assertIsNone(firing_step(self.origin,0,Vec3(14,0,0),[guard('p',-25)]))
        self.assertIsNone(firing_step(self.origin,0,Vec3(31,0,0),[]))

    @patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=())
    def test_back_up_and_resurvey_until_near_max_range(self,_):
        s=NS(player=NS(in_combat=False,target_guid='a',level=21),resources=NS(class_token='MAGE'),
             combat_target=NS(entry_id=1939,attackable=True,dead=False,reaction=2,fireball_in_range=True),
             action_spells=[NS(name='Frostbolt',in_range=True)])
        where=NS(position=self.origin,facing_rad=0,map_id=0)
        d=NS(combat_position=lambda s:where,direct_path_clear=lambda a,b:True,forward_object_route=True,
             keyboard=Mock(),wow_is_foreground=lambda:True,emergency_stop_requested=lambda:False)
        enemy=guard('a',13.9)
        awareness=NS(survey=Mock(return_value=(s,[enemy],())))
        def move(seconds):
            where.position=Vec3(where.position.x-4.5*seconds,0,0)
        make_range(s,d,awareness,'a',1939,lambda s,t:s,Mock(),sleep=move)
        self.assertAlmostEqual(where.position.distance_to(enemy.position),28.9)
        self.assertEqual(d.keyboard.key_down.call_count,5)
        self.assertEqual(d.keyboard.key_up.call_count,5)
        self.assertGreaterEqual(awareness.survey.call_count,5)

    @patch('wotlkbuddy.questing.hunt_routes.remember_pack')
    def test_blocked_brute_is_not_a_blind_advance(self,remember):
        with self.assertRaisesRegex(LiveControlError,'firing approach'):
            reject_blocked_caster_route(NS(forward_object_route=True),[guard('a',17)],[(17,'a')],
                self.origin,[Vec3(8,0,0)],player=NS(level=21))
        remember.assert_called_once()

    def test_final_mage_budget_checks_both_guards_floors(self):
        from wotlkbuddy.questing.encounter import guard_pull
        a,b=guard('a',28),guard('b',29,8)
        for m in (a,b):
            m.health,m.entry,m.level=417,1942,18
        s=NS(player=NS(level=21,health=407,max_health=407,in_combat=False,dead=False,target_guid='a'),
             resources=NS(mana=1125,max_mana=1125,class_token='MAGE'),
             combat_target=NS(entry_id=1942,attackable=True,dead=False,health=417,reaction=2),
             mage_supplies=NS(bandage_totals=(1,)),
             action_spells=[NS(name='Frost Nova',usable=True,cooldown_ms=0)])
        def plan(add):
            return guard_pull(s,a,[a,b,add],(),NS(assessing_travel_corridor=True),
                              NS(position=Vec3(0,0,0)),lambda _:None)
        self.assertEqual(plan(guard('floor',18,0,9)).enemies,(a,b))
        self.assertIsNone(plan(guard('stairs',18,0,3)))
        self.assertIsNone(plan(guard('close',29,8,8)))
