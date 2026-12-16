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
