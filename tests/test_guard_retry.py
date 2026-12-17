from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock,patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import gameobject_quests as travel
from wotlkbuddy.questing.threat_scan import execute_preemptive_pull


class GuardRetry(TestCase):
    def setUp(self):
        self.state=NS(player=NS(guid='mage',target_guid='D14A',in_combat=False),
                      combat_target=NS(entry_id=1939,health=356,dead=False,attackable=True,
                                       reaction=2,fireball_in_range=True),
                      current_cast_remaining_ms=0,current_cast_name='Frostbolt',quests=())
        self.driver=NS(forward_object_route=True,cast_action_spell=Mock(),chat=Mock())
        self.blocked=set()
        self.defend=Mock()
        self.elapsed=0

    def opener(self,impact):
        def fresh(s,delay=.15):
            self.elapsed+=delay
            elapsed=self.elapsed
            remaining=2.25-elapsed if self.driver.cast_action_spell.call_count==1 else 4.55-elapsed
            s.current_cast_remaining_ms=max(0,int(remaining*1000))
            if elapsed>=impact:
                s.player.in_combat=True
            return s
        with patch('wotlkbuddy.combat.runtime.selected_action',return_value=NS(name='Frostbolt',spell_id=7322,key=5)):
            execute_preemptive_pull(self.state,'D14A',1939,driver=self.driver,fresh=fresh,
                defend=self.defend,finish=lambda s:s,blocked=self.blocked,log=Mock())

    def test_delayed_follow_up_hands_off_to_defense(self):
        self.opener(5.3)
        self.assertEqual(self.driver.cast_action_spell.call_count,2)
        self.defend.assert_called_once()
        self.assertFalse(self.blocked)

    def test_unconfirmed_cast_rechecks_without_blacklisting(self):
        with self.assertRaisesRegex(LiveControlError,'unconfirmed ranged opener D14A'):
            self.opener(99)
        self.assertFalse(self.blocked)
        self.assertLess(self.elapsed,8)
        self.assertEqual(self.driver.cast_action_spell.call_count,2)

    def test_hunt_still_excludes_unhittable_targets(self):
        self.driver.forward_object_route=False
        self.opener(99)
        self.assertEqual(self.blocked,{'D14A'})

    def test_no_long_retreat_after_miss_and_blocked_angle(self):
        world=NS(position=Vec3(828.92,699.60,53.92),map_id=0,x=828.92,y=699.6,z=53.92)
        dest=Vec3(971.9,704.9,85)
        reasons=['Unsafe encounter: unconfirmed ranged opener D14A',
                 'Unsafe encounter: route closes into unverified caster aggro range; seek a verified firing approach',
                 'complete']
        sample=lambda:(self.state,world)
        with patch.multiple(travel,object_start=Mock(side_effect=lambda *a,**k:sample()),
                object_sampler=Mock(return_value=sample),interior_trace=Mock(return_value=()),
                object_route=Mock(return_value=(dest,False,[])),
                object_waypoints=Mock(return_value=(dest,[dest],[dest])),
                travel_object_segment=Mock(side_effect=[NS(stopped_reason=r) for r in reasons]),
                can_clear=Mock(return_value=True),guard_firing_route=Mock(return_value=None),
                recover_object_encounter=Mock(side_effect=AssertionError('global detour')),
                object_retreat_route=Mock(side_effect=AssertionError('retreat'))):
            result=travel.navigate_object_destination(self.state,dest,pid=1,world_position=Mock(),
                capture=Mock(),guard=Mock(),driver=self.driver,nav=Mock(),travel=Mock(),goal=NS(quest_id=461),
                started=0,max_seconds=600,now=lambda:1,sleep=Mock(),log=Mock(),fresh=lambda s:s)
            self.assertIs(result,self.state)
            self.assertEqual(travel.travel_object_segment.call_count,3)
            travel.guard_firing_route.assert_called_once()

    def test_retry_limit_and_elite_handling(self):
        self.assertFalse(travel.guard_retry_reason('Unsafe encounter: known realm elite patrol'))
        with self.assertRaises(travel.EncounterRouteUnavailable):
            travel.local_guard_retry('unconfirmed ranged opener D14A',self.state,None,self.driver,
                                     None,[],None,None,None,6)
