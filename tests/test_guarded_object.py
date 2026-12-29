from time import monotonic
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from wotlkbuddy.combat.blizzard import try_blizzard
from wotlkbuddy.combat.mage_tactics import holds_nova_for_casts
from wotlkbuddy.live.codec import ActionSpell, TelemetryError, _parse_blizzard
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.gameobject_quests import guard_firing_route, recover_object_encounter


def mob(guid,x):
    return NS(position=Vec3(x,0,0),guid=guid,entry=1939,name='Brute',
              classification='normal',level=17,health=386)


class TestGuardedObject(TestCase):
    def setUp(self):
        self.world=NS(map_id=0,position=Vec3(0,0,0))
        self.player=NS(guid='mage',level=20,max_health=392,health=392,dead=False,in_combat=False,target_guid='primary')
        self.state=NS(player=self.player)
        self.driver=NS(awareness=Mock(),combat_position=lambda s:self.world,corpse_mouse=Mock(),
                       aim_blizzard=Mock(),chat=Mock())

    def test_melee_curse_and_cloud_are_different(self):
        self.assertFalse(holds_nova_for_casts(1939))
        self.assertFalse(holds_nova_for_casts(1942))
        # Plague Weaver: its cloud and curse only lower stats (Spell.dbc).
        self.assertFalse(holds_nova_for_casts(1940))
        self.assertTrue(holds_nova_for_casts(1867))

    def test_elite_uses_planner_even_without_remembered_pack(self):
        dest=Vec3(112,0,0)
        path=(self.world.position,Vec3(50,30,0),dest)
        with patch('wotlkbuddy.questing.planned_route.plan_patrol_route',return_value=path):
            result=recover_object_encounter(self.driver,None,0,self.world,dest,
                sample=Mock(),guard=Mock(),log=Mock(),reason='route enters known realm elite patrol')
        self.assertEqual(result,path)

    def test_seek_a_shot_before_retreat_even_far_from_destination(self):
        brute=mob('guard',26)
        self.driver.dangerous_hunt_positions=[(brute.position,monotonic())]
        self.driver.awareness.survey.return_value=self.state,[brute],[]
        nav=NS(nearest_point=lambda m,p:p,find_path=lambda m,a,b:[a,b])
        refused=[]
        def plan():
            return guard_firing_route(self.state,self.world,self.driver,nav,refused,Mock(),Mock())
        with patch('wotlkbuddy.questing.camp_clearing.sight_line',return_value=True):
            first=plan()
            self.assertLess(first[-1].distance_to(self.world.position),10)
            self.assertNotEqual(first[-1],plan()[-1])
            brute.position=Vec3(34,0,0)
            self.assertIsNone(plan())
            brute.position=Vec3(26,0,0)
            brute.classification='elite'
            self.assertIsNone(plan())

    def test_invalid_aim_rejected(self):
        with self.assertRaises(TelemetryError):
            _parse_blizzard(['BZ','0x123'],None)

    def run_pair(self,lose=False,bound=True):
        self.player.in_combat=True
        other='0xF130000793021FC8'
        self.driver.awareness.survey.return_value=self.state,[mob('primary',12),mob(other,13)],[]
        def frame(obs,aim=False):
            return NS(player=self.player,combat_target=NS(entry_id=1939,attacks_player=True),
                truncated=False,actionbar_page=1,current_cast_remaining_ms=0,
                target_auras=('Frost Nova',),spell_targeting=aim,blizzard_observation=obs,
                action_spells=(ActionSpell(1,10,'Blizzard',True,None,0),) if bound else ())
        fresh=Mock(side_effect=[frame(other),frame('-'),frame(other),frame('-' if lose else other,True),frame('channel'),frame(None)])
        if lose:        # it runs off while the cursor is up
            self.driver.aim_blizzard.side_effect=lambda *_:setattr(
                self.driver.awareness.survey,'return_value',(self.state,[mob('primary',12)],[]))
        try_blizzard(frame('-'),self.driver,fresh,Mock())
        return self.driver.corpse_mouse.return_value.left_click

    def test_confirm_pair_before_click(self):
        self.run_pair().assert_called_once()
        self.driver.chat.assert_not_called()

    def test_full_bar_preserves_existing_buttons(self):
        self.run_pair(bound=False).assert_called_once()
        self.assertEqual(self.driver.aim_blizzard.call_args.args[1],'spellbook')

    def test_lost_second_root_cancels_cursor(self):
        self.run_pair(lose=True).assert_not_called()
        self.driver.chat.assert_called_once_with('/stopspelltarget')
