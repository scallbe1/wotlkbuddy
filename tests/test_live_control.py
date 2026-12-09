"""All movement tests are mocked: no real Windows keys are emitted."""
from dataclasses import replace
import ctypes
import os
import unittest

from wotlkbuddy.live.codec import ClientTelemetry, PlayerRecord, QuestObjective, QuestRecord
from wotlkbuddy.live.control import (WindowsKeyboard,
                                     _INPUT)
from wotlkbuddy.live.observe import observe_quests, summarize_telemetry


class FakeKeyboard:
    def __init__(self, focus=True):
        self.focus = focus
        self.events = []

    def wow_is_foreground(self):
        self.events.append('check-focus')
        return self.focus

    def key_down(self, scan_code):
        self.events.append(('down', scan_code))

    def key_up(self, scan_code):
        self.events.append(('up', scan_code))


def state(seq=1, x=0.37, y=0.44, **player_changes):
    p = PlayerRecord('TestPilot', '0x025E', 12, 247, 247, False, False, x, y, 1, 12,
                     'Darkshore', '', '')
    return ClientTelemetry(seq, replace(p, **player_changes),
        (QuestRecord(2138, 16, False, 'Cleansing of the Infected',
           (QuestObjective(1, False, 'monster', 'Rabid Thistle Bear slain: 0/20'),)),),
        truncated=False)


class LiveProbeTests(unittest.TestCase):
    def test_windows_keyboard_guard(self):
        if os.name != 'nt':
            with self.assertRaisesRegex(OSError, 'Windows'):
                WindowsKeyboard()
        elif ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(_INPUT), 40)

class QuestObserverTests(unittest.TestCase):
    def test_read_only_objective_progress(self):
        result = observe_quests(state())[0]
        self.assertEqual((result.quest_id, result.title),
                         (2138, 'Cleansing of the Infected'))
        self.assertEqual((result.objectives[0].current, result.objectives[0].required),
                         (0, 20))
        self.assertIn('Rabid Thistle Bear', summarize_telemetry(state()))

    def test_event_objective_not_falsely_quantified(self):
        p = state()
        q = QuestRecord(984, 14, False, 'How Big a Threat?',
                        (QuestObjective(1, False, 'event', 'Find a corrupt furbolg camp'),))
        result = observe_quests(replace(p, quests=(q,)))
        self.assertIsNone(result[0].objectives[0].current)
        self.assertIsNone(result[0].objectives[0].required)

    def test_partial_journal_remains_marked_truncated(self):
        self.assertIn('TRUNCATED', summarize_telemetry(replace(state(), truncated=True)))


if __name__ == '__main__':
    unittest.main()

class LiveCommandGuardTests(unittest.TestCase):
    def test_human_readable_status_uses_real_quest_data(self):
        import argparse
        import contextlib
        import io
        from unittest.mock import patch
        from wotlkbuddy.cli import _live_status
        stream = io.StringIO()
        with patch('wotlkbuddy.live.capture.capture_monitor', return_value=state()), \
                contextlib.redirect_stdout(stream):
            _live_status(argparse.Namespace(monitor=0, countdown=0))
        self.assertIn('Cleansing of the Infected', stream.getvalue())
        self.assertIn('0/20', stream.getvalue())
