from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from wotlkbuddy.combat.wards import WardResponse
from wotlkbuddy.live.codec import ActionSpell, CombatTarget, parse_payload, TelemetryError

OWNER = '0xF130000775003D0D'
WARD = '0xF130000123000001'
PLAYER = f'P\tTras\tplayer\t19\t377\t377\t1\t0\t0\t0\t0\t0\tZone\t{OWNER}\tLakestalker'
BLAST = ActionSpell(3, 2136, 'Fire Blast', True, True, 0)
BOLT = ActionSpell(5, 116, 'Frostbolt', True, True, 0)


class TestWards(TestCase):
    def setUp(self):
        self.start = parse_payload((PLAYER + f'\nWT\t{WARD}\tHealing Ward').encode(), 1)
        self.ward = replace(self.start, player=replace(self.start.player, target_guid=WARD),
                            combat_target=CombatTarget(0x123, 5, 5, False, True, True, False, 3),
                            action_spells=(BOLT, BLAST), target_ward=None)
        self.driver = Mock(spec=['target_objective_name', 'cast_action_spell', 'chat'])
        self.response = WardResponse()

    def run_frames(self, *frames):
        return self.response.respond(self.start, driver=self.driver,
                                     fresh=Mock(side_effect=frames), log=lambda msg: None)

    def test_blast_and_return(self):
        self.assertEqual(self.run_frames(self.ward, self.ward, self.start), (self.start, True))
        self.driver.target_objective_name.assert_called_once_with('Healing Ward')
        self.driver.cast_action_spell.assert_called_once_with(self.ward, 2136)
        self.driver.chat.assert_called_once_with('/targetlasttarget')

    def test_a_totem_gone_while_he_turns_to_it_is_no_fault(self):
        """Live 20261228-074748, four times: the hunt was broken off and begun again."""
        from wotlkbuddy.live.world_position import WorldPositionError
        self.driver = Mock(spec=['target_objective_name', 'cast_action_spell', 'chat', 'face_combat_target'])
        self.driver.face_combat_target.side_effect = WorldPositionError('Addon-selected NPC GUID is not in WoW object manager')
        self.assertEqual(self.run_frames(self.ward, self.start), (self.start, True))
        self.driver.cast_action_spell.assert_not_called()

    def test_bolt_if_blast_cooling_down(self):
        w = replace(self.ward, action_spells=(replace(BLAST, cooldown_ms=5000), BOLT))
        self.run_frames(w, w, self.start)
        self.driver.cast_action_spell.assert_called_once_with(w, 116)

    def test_wrong_guid_and_retry_bound(self):
        other = replace(self.ward, player=replace(self.ward.player, target_guid=WARD[:-1]+'2'))
        self.run_frames(other, self.start)
        self.assertFalse(self.run_frames()[1])
        self.driver.cast_action_spell.assert_not_called()

    def test_no_action_in_range(self):
        w = replace(self.ward, action_spells=(replace(BLAST, in_range=False),))
        self.run_frames(w, w, w, self.start)
        self.driver.cast_action_spell.assert_not_called()

    def test_friendly(self):
        self.run_frames(replace(self.ward, combat_target=replace(self.ward.combat_target, reaction=5)), self.start)
        self.driver.cast_action_spell.assert_not_called()

    def test_legacy_payload(self):
        self.start = parse_payload(PLAYER.encode(), 1)
        self.assertFalse(self.run_frames()[1])
        self.driver.target_objective_name.assert_not_called()

    def test_malformed_ward(self):
        with self.assertRaises(TelemetryError):
            parse_payload((PLAYER + '\nWT\tinvalid\tHealing Ward').encode(), 1)

    def test_hover_confirms_twice(self):
        self.driver = Mock(spec=['target_objective_name', 'cast_action_spell', 'chat', 'corpse_mouse'])
        hover = replace(self.start, mouse_world_dead=False, mouse_world_guid=WARD)
        self.run_frames(hover, hover, hover, self.ward, self.ward, self.start)
        self.driver.corpse_mouse.return_value.left_click.assert_called_once()
        self.driver.cast_action_spell.assert_called_once_with(self.ward, 2136)

    def test_retained_lakestalker_after_facing(self):
        from wotlkbuddy.questing.defense import still_authorized
        mob = CombatTarget(1909, 150, 404, False, True, True, False, 3)
        state = replace(self.start, combat_target=mob)
        driver = SimpleNamespace(_encounter_attackers={OWNER})
        self.assertTrue(still_authorized(state, OWNER, 1909, driver))
        self.assertFalse(still_authorized(state, WARD, 1909, driver))

    def test_unproven_lakestalker_stays_excluded(self):
        from wotlkbuddy.questing.defense import still_authorized
        mob = CombatTarget(1909, 150, 404, False, True, True, False, 3)
        state = replace(self.start, combat_target=mob)
        self.assertFalse(still_authorized(state, OWNER, 1909, SimpleNamespace()))

    def test_target_changed_while_facing(self):
        self.driver = Mock(spec=['target_objective_name', 'cast_action_spell', 'chat', 'face_combat_target'])
        self.driver.face_combat_target.return_value = self.start
        self.run_frames(self.ward)
        self.driver.cast_action_spell.assert_not_called()
