"""Regression cases from manual Frostbolt pulls and lower-floor travel."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from wotlkbuddy.combat.blizzard import blizzard_group
from wotlkbuddy.combat.runtime import selected_action
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import ActionSpell
from wotlkbuddy.questing.elite_avoidance import patrol_path_clear,route_patrol_offenders
from wotlkbuddy.questing.elite_threats import Zone


def mob(guid,x,y=0):
    return NS(guid=guid,entry=1942,position=Vec3(x,y,0),health=395,level=18)


def fresh_walls():
    from wotlkbuddy.questing import sight
    sight._sight.cache_clear()
    sight._shot.cache_clear()
    sight._unreadable.clear()


class ManualMageLessons(TestCase):
    def setUp(self):
        self.state=NS(truncated=False,player=NS(target_guid='first',dead=False,level=20,health=392,max_health=392),
                      resources=NS(class_token='MAGE',mana=900,max_mana=1096),
                      combat_target=NS(entry_id=1942,attackable=True,attacks_player=True,
                                       health=300,max_health=417,dead=False,reaction=2),
                      current_cast_remaining_ms=0,player_auras=(),target_auras=('Frostbolt',),
                      action_spells=(ActionSpell(2,3140,'Fireball',True,True,0),
                                     ActionSpell(5,7322,'Frostbolt',True,True,0)))

    def test_repeat_bolt_but_preserve_range_resistance_and_execute(self):
        s=self.state
        # Level 20: Frostbolt rank 4 out-damages Fireball rank 4 (bolt_choice).
        self.assertEqual(selected_action(s).name,'Frostbolt')
        with patch('wotlkbuddy.combat.resistances.resisted_bolt',return_value='Frostbolt'):
            self.assertEqual(selected_action(s).name,'Fireball')
        s.action_spells+=(ActionSpell(8,2137,'Fire Blast',True,True,0),)
        s.combat_target.health=14
        self.assertEqual(selected_action(s).name,'Fire Blast')
        s.combat_target.health=300
        s.action_spells=s.action_spells[:1]
        self.assertEqual(selected_action(s).name,'Fireball')

    def test_level_nineteen_chains_fireball_like_the_operator(self):
        """Demo 20261221-125252: Fireball opens and keeps going at level 19."""
        s=self.state
        s.player.level=16
        s.action_spells=(ActionSpell(2,8400,'Fireball',True,True,0),
                         ActionSpell(5,7322,'Frostbolt',True,True,0))
        self.assertEqual(selected_action(s).name,'Fireball')

    def check_pair(self,known,unknown=()):
        driver=NS(combat_position=lambda s:NS(position=Vec3(0,0,0)),
                  awareness=NS(survey=lambda *a,**kw:(self.state,known,unknown)))
        return [m.guid for m in blizzard_group(self.state,driver)[0]]

    def test_local_pair_with_distant_camp(self):
        pair=[mob('first',10.8),mob('second',10,2)]
        camp=[mob(str(i),30,i) for i in range(35)]
        self.assertEqual(self.check_pair(pair+camp),['first','second'])
        self.assertFalse(self.check_pair(pair+camp+[mob('add',18)]))
        self.assertFalse(self.check_pair(pair+camp,[mob('unknown',4)]))
        # The operator 20261224: his own Blizzard does not hurt him, so close by is fine.
        self.assertEqual(self.check_pair([mob('first',7.4),mob('second',7.5)]),['first','second'])

    def test_lower_walk_requires_static_obstruction_and_stationary_spawn(self):
        path=(Vec3(0,0,61),Vec3(16,0,61))
        fixed=Zone(8,4,76,30,'Stationary',0)
        fresh_walls()
        self.addCleanup(fresh_walls)
        with patch('wotlkbuddy.questing.sight.wall_atlas') as atlas:
            atlas.return_value.clear.return_value=False
            self.assertTrue(patrol_path_clear(path,[fixed]))
            self.assertEqual(route_patrol_offenders(path,[fixed]),())
            self.assertFalse(patrol_path_clear(path,[Zone(8,4,76,30,'Patrol')]))
            fresh_walls()
            atlas.return_value.clear.return_value=None
            self.assertFalse(patrol_path_clear(path,[fixed]))
            fresh_walls()
            atlas.return_value.clear.side_effect=lambda m,a,b:b.x>14
            self.assertFalse(patrol_path_clear(path,[fixed]))
            atlas.return_value=None
            self.assertFalse(patrol_path_clear(path,[fixed]))

    def time_pull(self,frames):
        from wotlkbuddy.questing.pull_windows import time_guard_pull
        self.state.player.in_combat=False
        where=NS(position=Vec3(0,0,0),map_id=0)
        remaining=iter(frames)
        awareness=NS(_fresh=lambda s:s,survey=lambda s,w,probe:(s,next(remaining),()))
        self.waits=[]
        return time_guard_pull(self.state,frames[0][0],next(remaining),where,
            awareness=awareness,player_position=lambda s:where,sleep=self.waits.append,
            log=lambda _:None)[1]

    def test_patrol_must_clear_player_and_guard_twice(self):
        selected=mob('first',26)
        selected.name='Guard'
        selected.entry=1943
        self.state.combat_target.entry_id=1943
        frames=[(selected,mob('patrol',x,y)) for x,y in
                ((19,9),(22,10),(26,13),(28,17),(29,18))]
        self.assertEqual(self.time_pull(frames),frames[-1])
        self.assertEqual(len(self.waits),4)
        self.assertIsNone(self.time_pull(frames[:2]+[(selected,)]))
        self.assertEqual(self.time_pull(frames[:1]*5),frames[0])
        self.assertIsNone(self.time_pull(frames[:2]+frames[1:2]*35))

    def test_fixed_room_requires_cover_across_lower_walk(self):
        path=(Vec3(997,689,69.8),Vec3(999,689,69.8))
        fixed=Zone(1003.79,690.01,76.19,30,'Stationary',0)
        fresh_walls()
        self.addCleanup(fresh_walls)
        with patch('wotlkbuddy.questing.sight.wall_atlas') as atlas:
            atlas.return_value.clear.return_value=False
            self.assertTrue(patrol_path_clear(path,[fixed]))
            fresh_walls()
            atlas.return_value.clear.side_effect=lambda m,a,b:b.y>689.5
            self.assertFalse(patrol_path_clear(path,[fixed]))
