from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.gameobject_quests import guard_lookout
from wotlkbuddy.questing.guard_watch import GuardWatch,load_routes
from wotlkbuddy.questing.threat_scan import local_corridor_observation


def brute(guid,x,y=0):
    return Enemy(guid,1939,'Rot Hide Brute',Vec3(x,y,0),16,'normal',356)


class GuardTiming(TestCase):
    def setUp(self):
        self.world=NS(position=Vec3(0,0,0),map_id=0)
        self.driver=NS(forward_object_route=True,combat_position=lambda s:self.world)
        self.state=NS(player=NS(level=21,health=407,max_health=407,dead=False,in_combat=False),
                      resources=NS(mana=1125,max_mana=1125))
        self.logs=[]
        self.guard=brute('static',29)

    def scan(self,frames,clear,fresh=lambda s,d:s):
        samples=iter(frames)
        with patch('wotlkbuddy.questing.threat_scan.patrol_scan_gate',return_value=False):
            return local_corridor_observation(self.state,self.world,[Vec3(35,0,0)],driver=self.driver,
                awareness=NS(survey=lambda *a,**kw:(self.state,next(samples),())),
                fresh=fresh,blocked=set(),detection_yards=35,corridor_yards=19,
                direct_path_clear=clear,log=self.logs.append)

    def test_same_entry_slow_patrol_pauses_then_clears_guard_twice(self):
        frames=[(self.guard,brute('roamer',29,y)) for y in (9,9.3,9.6,9.9,10,10,11,13,15,17,18)]
        result=self.scan(frames,lambda a,b:True)
        self.assertEqual(result[3],[(29.,'static',1939)])
        self.assertEqual(result[1],frames[-1])
        self.assertTrue(any('static stationary guard' in l for l in self.logs))
        self.assertTrue(any('roamer patrol' in l for l in self.logs))

    def test_hidden_patrol_walks_off_while_guard_becomes_visible(self):
        frames=[(self.guard,brute('roamer',29,y)) for y in range(7,18)]+[(self.guard,)]
        result=self.scan(frames,lambda a,b:b.y==0 and bool(self.driver.stationary_guards))
        self.assertEqual(result[3],[(29.,'static',1939)])
        self.assertFalse(result[4])

    def test_defense_preempts_watch(self):
        def aggro(s,d):
            s.player.in_combat=True
            return s
        self.assertTrue(self.scan([(self.guard,)],lambda a,b:False,aggro)[-1])

    def test_map_specific_waypoints_extend_observation_for_paused_patrol(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'CreaturePatrols.local.tsv'
            p.write_text('1939\t0\t42\t17\t1\t28\t0\t0\n1939\t0\t42\t17\t2\t30\t0\t0\n')
            self.driver.guard_routes=load_routes(p.parent/'CreatureSpawns.db',self.logs.append)
        watch=GuardWatch(self.driver,self.world,self.logs.append)
        for _ in range(6):
            self.assertEqual(watch.classify(self.guard),'possible patrol')
        self.assertEqual(watch.classify(brute('static',31)),'patrol')
        self.world.map_id=1
        self.assertEqual(GuardWatch(self.driver,self.world,self.logs.append).classify(self.guard),'observing')

    def test_hidden_fixed_guard_gets_short_checked_lookout(self):
        nav=NS(nearest_point=lambda mid,p:p,find_path=lambda mid,a,b:[a,b],segment_clear=lambda *a:True)
        def look(enemies):
            return guard_lookout(self.world,[self.guard],{'static'},enemies,self.state.player,
                                 nav,[],lambda:None,self.logs.append)
        self.assertEqual(look([self.guard])[-1],Vec3(5,0,0))
        self.assertIsNone(look([self.guard,brute('near',20)]))
        nav.segment_clear=lambda *a:False
        self.assertIsNone(look([self.guard]))

    def test_two_roamers_select_isolated_brute_and_send_frostbolt(self):
        from wotlkbuddy.questing.threat_scan import execute_preemptive_pull
        from wotlkbuddy.live.codec import ActionSpell
        frames=[(brute('D120',x),brute('D14A',30,y))
                for x,y in [(24,13),(23,14),(22,15),(21,16),(20,17)]]
        result=self.scan(frames,lambda a,b:True)
        self.assertEqual(result[3],[(21.,'D120',1939)])
        s=self.state
        s.player.target_guid='D120'
        s.resources.class_token='MAGE'
        s.truncated=False
        s.player_auras=s.target_auras=()
        s.quests=()
        s.combat_target=NS(entry_id=1939,health=356,max_health=356,attackable=True,
                           dead=False,reaction=2,fireball_in_range=True,attacks_player=False)
        s.current_cast_name='Frostbolt'
        s.current_cast_remaining_ms=0
        s.action_spells=[ActionSpell(5,7322,'Frostbolt',True,True,0)]
        plan=self.assess(result[1],s)
        self.assertTrue(plan.allowed)
        # The fight check counts the roaming brute walking in as well; both are
        # five levels below a level 21 mage, so the pull is taken.
        self.assertEqual([m.guid for m in plan.enemies][0],'D120')
        casts=[]
        self.driver.cast_action_spell=lambda state,spell:casts.append(spell)
        def fresh(state,delay):
            state.player.in_combat=True
            return state
        execute_preemptive_pull(s,'D120',1939,driver=self.driver,fresh=fresh,defend=lambda s:s,
                               finish=lambda s:s,blocked=set(),log=self.logs.append)
        self.assertEqual(casts,[7322])

    def test_moving_pair_gets_assessed_and_must_have_defenses(self):
        from wotlkbuddy.questing.pull_windows import time_guard_pull
        frames=[(brute('D120',24-i),brute('D14A',29-i)) for i in range(10)]
        result=self.scan(frames,lambda a,b:True)
        self.assertEqual(result[3][0][1],'D120')
        a,b=result[1]
        s=self.state
        s.player.target_guid=a.guid
        s.resources.class_token='MAGE'
        s.mage_supplies=NS(bandage_totals=(2,))
        s.action_spells=[NS(name='Frost Nova',usable=True,cooldown_ms=0)]
        s.combat_target=NS(entry_id=1939,attackable=True,dead=False,health=356,reaction=2)
        def verify():
            samples=iter([(brute('D120',16+i*.5),brute('D14A',21+i*.5)) for i in range(36)])
            awareness=NS(_fresh=lambda st:st,survey=lambda *args,**kw:(s,next(samples),()))
            return time_guard_pull(s,a,(a,b),self.world,awareness=awareness,player_position=lambda _:self.world,
                    sleep=lambda _:None,log=self.logs.append,patrol_pair=self.driver.patrol_pair)[1]
        self.assertEqual(len(verify()),2)
        plan=self.assess((a,b),s)
        self.assertTrue(plan.allowed)
        self.assertEqual(len(plan.enemies),2)
        s.action_spells[0].cooldown_ms=20000
        self.assertIsNone(verify())

    def test_blocked_roamer_requests_an_angle_instead_of_waiting_for_a_guard(self):
        frames=[(brute('D120',22+i),) for i in range(10)]
        result=self.scan(frames,lambda a,b:False)
        self.assertFalse(result[3])
        self.assertTrue(result[4])
        self.assertTrue(any('firing angle' in l for l in self.logs))

    def assess(self,enemies,s):
        from wotlkbuddy.questing.encounter import survey_spatial_pull
        self.driver.assessing_travel_corridor=True
        s.combat_target.level=16
        s.combat_target.classification='normal'
        awareness=NS(survey=lambda *a,**kw:(s,enemies,()),acquire=lambda *a:s,_fresh=lambda st:st)
        # Rot Hide Brutes heal: the fight check takes the pair and the opener
        # sheeps the healer (crowd_control has its own tests).
        with patch('wotlkbuddy.questing.elite_avoidance.route_patrols',return_value=()), \
                patch('wotlkbuddy.combat.crowd_control.prepare_linked_pull',
                      side_effect=lambda st,plan,*a,**kw:(st,plan)):
            _,plan=survey_spatial_pull(initial=s,driver=self.driver,awareness=awareness,position=self.world,
                chosen_guid='D120',player_position=lambda _:self.world,target_position=lambda _:enemies[0].position,
                quest_entries=(),log=self.logs.append,sleep=lambda _:None)
        return plan
