"""Diagnostics hygiene for long runs: dated per-character run logs, throttled
repeat notices, and fast give-up on auto-use vendor items."""
import tempfile
import unittest
from types import SimpleNamespace

from wotlkbuddy.live import console_log
from wotlkbuddy.live.travel_observation import _note_scan


class RunLogFile(unittest.TestCase):
    def tearDown(self):
        console_log.stop_run_log()

    def test_lines_mirror_and_identity_rename(self):
        with tempfile.TemporaryDirectory() as here:
            path = console_log.start_run_log(here, version='9.9.9',
                                             stamp='20261128-210000',
                                             force=True)
            self.assertTrue(path.endswith('run-20261128-210000.log'))
            console_log.log_console('Icy Veins active', stream=open('/dev/null', 'w')
                                    if not _windows() else _null_stream())
            renamed = console_log.set_run_log_identity('Aarr', 'MAGE', 12)
            self.assertTrue(renamed.endswith('Aarr_MAGE_lvl12_v9.9.9_20261128-210000.log'))
            console_log.log_console('Made a mana gem', stream=_null_stream())
            console_log.stop_run_log()
            with open(renamed, encoding='utf-8') as handle:
                text = handle.read()
            self.assertIn('Icy Veins', text)
            self.assertIn('Made a mana gem', text)

    def test_second_start_is_idempotent(self):
        with tempfile.TemporaryDirectory() as here:
            first = console_log.start_run_log(here, version='1',
                                              stamp='20260101-000000',
                                              force=True)
            second = console_log.start_run_log(here, version='1',
                                               stamp='20260102-000000',
                                               force=True)
            self.assertEqual(first, second)
            console_log.stop_run_log()

    def test_identity_without_run_log_is_harmless(self):
        self.assertIsNone(console_log.set_run_log_identity('Aarr', 'MAGE', 12))


def _windows():
    import os
    return os.name == 'nt'


def _null_stream():
    import os
    return open(os.devnull, 'w')


class ScanNoteThrottle(unittest.TestCase):
    def test_repeats_suppressed_inside_window(self):
        notes = []
        clock = {'t': 100.0}
        state = SimpleNamespace()
        for offset in (0.0, 1.0, 2.0, 14.0, 16.0):
            clock['t'] = 100.0 + offset
            _note_scan(notes.append, state, lambda c=clock: c['t'])
        self.assertEqual(len(notes), 2)  # first scan and one after 15s

    def test_message_text_unchanged(self):
        notes = []
        state = SimpleNamespace()
        _note_scan(notes.append, state, lambda: 500.0)
        self.assertEqual(
            notes[0],
            'Scanning upcoming path legs for nearby creature threats '
            'before advancing')


class AutoUseSaleGiveUp(unittest.TestCase):
    """A right-clicked auto-use item empties the slot with no payment; the
    sale must give up in ~2.5s of grace, not the full observation window."""

    def _frame(self, *, held, money, sequence):
        item = SimpleNamespace(bag=1, slot=2, item_id=3370)
        return SimpleNamespace(
            sequence=sequence, merchant_open=True, merchant_scan_complete=True,
            merchant_items=((item,) if held else ()),
            resources=SimpleNamespace(money_copper=money))

    def test_gone_unpaid_early(self):
        from wotlkbuddy.questing.merchant import _observe_sale
        clock = {'t': 0.0}
        frames = [self._frame(held=False, money=1000, sequence=seq)
                  for seq in range(2, 400)]
        state = {'i': 0}

        def capture():
            frame = frames[min(state['i'], len(frames) - 1)]
            state['i'] += 1
            return frame

        def sleep(seconds):
            clock['t'] += seconds

        baseline = self._frame(held=True, money=1000, sequence=1)
        latest = self._frame(held=False, money=1000, sequence=2)
        state['i'] = 1
        item = SimpleNamespace(bag=1, slot=2, item_id=3370,
                               vendor_price=10, quantity=1)
        status, _ = _observe_sale(baseline, latest, item, 7,
                                  capture=capture, guard=lambda s: s,
                                  sleep=sleep, now=lambda: clock['t'])
        self.assertEqual(status, 'gone-unpaid')
        self.assertLess(clock['t'], 5.0)  # gave up long before the 7s window


if __name__ == '__main__':
    unittest.main()
