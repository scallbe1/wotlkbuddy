"""Regression tests for guarded first NPC quest pickup. No WoW keys sent."""
import unittest
from unittest.mock import patch

from wotlkbuddy.questing.interaction import (KeyboardQuestInput)
from wotlkbuddy.questing.profile import QuestingProfile, OrderStep
from wotlkbuddy.live.codec import (ClientTelemetry, PlayerRecord, PlayerResources,
                                  QuestDialog, QuestRecord, TelemetryError, parse_payload)


PROFILE = QuestingProfile(
    'Tirisfal Undead', 'Tirisfal.xml', (), (),
    (OrderStep('runto', world_position=None, conditions=('Me.MapId != 0',)),
     OrderStep('pickup', quest_id=363, name='Rude Awakening', entry=1568,
               npc_name='Undertaker Mordo')),
    0.2, 2, ())


class MockGame:
    def __init__(self):
        self.target_name = ''
        self.ui = QuestDialog('none', 0)
        self.quests = ()
        self.time = 0.0
        self.seq = 0
        self.combat = False
        self.focus = True
        self.stop = False
        self.block_target = False
        self.block_interaction = False
        self.prevent_acceptance = False
        self.wrong_dialog = False
        self.dialog_quest_id = 363
        self.dialog_title = 'Rude Awakening'
        self.old_addon = False
        self.commands = []
        self.character_name = 'StarterMage'
        self.guid = 'GUID_StarterMage'

    def wow_is_foreground(self):
        return self.focus

    def emergency_stop_requested(self):
        return self.stop

    def chat(self, command):
        self.commands.append(command)
        if command == '/targetexact Undertaker Mordo' and not self.block_target:
            self.target_name = 'Undertaker Mordo'
        elif command == '/run AcceptQuest()' and not self.prevent_acceptance:
            self.quests = (QuestRecord(363, 1, False, 'Rude Awakening'),)
            self.ui = QuestDialog('none', 0)

    def interact(self):
        self.commands.append('F')
        if not self.block_interaction:
            self.ui = QuestDialog('detail', 364 if self.wrong_dialog else self.dialog_quest_id,
                                  self.dialog_title)

    def sleep(self, dt):
        self.time += dt

    def capture(self):
        self.seq = (self.seq + 1) % 256
        p = PlayerRecord(self.character_name, self.guid, 1, 50, 50, self.combat,
                         False, 0.3, 0.4, 2, 12, 'Deathknell', '', self.target_name)
        r = PlayerResources(100, 100, 16, 16, 100, 0, 0, 'MAGE', 'Scourge')
        return ClientTelemetry(self.seq, p, self.quests, resources=r,
                               dialog=None if self.old_addon else self.ui)


class QuestPickupTests(unittest.TestCase):
    def test_guarded_driver_refuses_arbitrary_chat(self):
        class Key:
            def wow_is_foreground(self):return True
            def emergency_stop_requested(self):return False
            def key_down(self, scan):raise AssertionError('No input expected')
            def key_up(self, scan):raise AssertionError('No input expected')
        d = object.__new__(KeyboardQuestInput)
        d.keyboard = Key()
        d.interact_key = 'f'
        with self.assertRaisesRegex(ValueError, 'Only verified'):
            d.chat('/run DeleteCharacter()')
        with self.assertRaisesRegex(ValueError, 'Only verified'):
            d.chat('/targetexact X\n/run DeleteCharacter()')

    def test_keyboard_scan_codes_for_quest_commands(self):
        class Key:
            def __init__(self):self.calls=[]
            def wow_is_foreground(self):return True
            def emergency_stop_requested(self):return False
            def key_down(self, scan):self.calls.append(('down',scan))
            def key_up(self, scan):self.calls.append(('up',scan))
        d = object.__new__(KeyboardQuestInput)
        d.keyboard = Key()
        d.interact_key = 'f'
        with patch('wotlkbuddy.questing.interaction.real_sleep', lambda _: None):
            d.chat('/run AcceptQuest()')
            d.interact()
        self.assertEqual(len([a for a,b in d.keyboard.calls if a == 'down']),
                         len([a for a,b in d.keyboard.calls if a == 'up']))
        self.assertEqual(d.keyboard.calls[-2:], [('down',0x21),('up',0x21)])
        self.assertTrue(all(0 < sc < 0x60 for _, sc in d.keyboard.calls))


class DialogTelemetryTests(unittest.TestCase):
    P = (b'P\tStarterMage\tGUID\t1\t50\t50\t0\t0\t0.3\t0.4\t2\t12\tDeathknell\t\t\n')

    def test_dialog_record_valid_and_backward_compatible(self):
        dialog = parse_payload(self.P + b'I\tdetail\t363\n', 1).dialog
        self.assertEqual(dialog, QuestDialog('detail', 363))
        self.assertIsNone(parse_payload(self.P, 1).dialog)
        self.assertEqual(parse_payload(self.P + b'I\tgossip\t0\n', 1).dialog.kind,
                         'gossip')

    def test_new_dialog_title_record_and_legacy_id_only(self):
        record = parse_payload(self.P + b'I\tdetail\t0\tRude Awakening\n', 1).dialog
        self.assertEqual(record, QuestDialog('detail', 0, 'Rude Awakening'))
        self.assertEqual(parse_payload(self.P + b'I\tdetail\t363\n', 1).dialog,
                         QuestDialog('detail', 363, ''))

    def test_invalid_dialogs_rejected(self):
        for row in (b'I\tdetail\tx\n', b'I\tgoofy\t363\n',
                    b'I\tnone\t363\n', b'I\tdetail\t-5\n',
                    b'I\tdetail\t363\nI\treward\t363\n',
                    b'I\tgossip\t0\tRude Awakening\n',
                    b'I\tdetail\t0\t' + b'a' * 101 + b'\n'):
            with self.subTest(row=row), self.assertRaises(TelemetryError):
                parse_payload(self.P + row, 2)


if __name__ == '__main__':
    unittest.main()
