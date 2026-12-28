"""The operator, 20261227: 'The screen had locked.'"""
import os

import pytest

from wotlkbuddy.live import screen_lock

QUIET = dict(saver=0, saver_seconds=900, saver_locks=0, ignores_programs=1, policy_seconds=0, phone=0)


@pytest.mark.parametrize('settings,words', [
    ({}, 'nothing found'),
    ({'saver': 1, 'saver_locks': 1}, "the screen saver after 15 minutes, with a password; and Windows does not count"),
    ({'policy_seconds': 600}, 'a Windows policy after 10 minutes'),
    ({'phone': 1, 'ignores_programs': 0}, 'Dynamic Lock, when the paired phone goes out of reach')])
def test_the_log_names_what_locks_the_screen(settings, words):
    lines = []
    screen_lock.report(lines.append, lambda: {**QUIET, **settings})
    assert len(lines) == 1 and words in lines[0]


def test_a_failed_read_does_not_stop_the_run():
    lines = []
    screen_lock.report(lines.append, lambda: (_ for _ in ()).throw(OSError('no')))
    assert 'could not be read' in lines[0]


@pytest.mark.skipif(os.name != 'nt', reason='Windows calls')
def test_windows_answers():
    assert set(screen_lock.read_settings()) == set(QUIET)
    assert screen_lock.locked() in (True, False)
