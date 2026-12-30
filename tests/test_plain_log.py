"""The operator 20261227: 'pedantic crap in the log ... what the hell is a D-turn'."""
import re

import pytest

from wotlkbuddy.live import console_log
from wotlkbuddy.live.plain_log import PlainLog


@pytest.mark.parametrize('line', [
    'Calibrating D-turn using verified live facing (no forward movement)',
    'Calibrated turn direction=-1, rate=3.27 rad/s',
    'Cast pace: 1.8s from the last cast ending to this Frostbolt (the operator takes 0.2-0.5s): facing 0.6s',
    'Object awareness: 3 nearby objects, 2 confirmed hostile, 1 potential faction/template hostile, 0 passive ignored',
    'Reusing verified turn calibration: direction=-1, rate=3.27 rad/s',
    '    "cycle": 3,', '  }',
])
def test_measurements_are_for_the_details_only(line):
    assert PlainLog().line(line) is None


def test_the_start_of_a_run_is_three_lines():
    """The operator 20261230: 'this is ugly and meaningless dialog for starting up a bot'."""
    log = PlainLog()
    said = [log.line(line) for line in (
        'Version 9226027', 'Newer version running; carrying on in 2s',
        'Reading the addon from memory (found in 1.5s); the monitor may be off',
        'What can lock this screen: the screen saver after 5 minutes, with a password',
        'The screen saver and its lock are off until this run ends',
        'Arlan, level 30, 44,921 of 47,400 XP', 'Session supervising interruption: corpse',
        'Priority 1 Stay alive: Recover corpse safely (verified death; starting corpse recovery)')]
    assert [s for s in said if s] == ['Version 9226027', 'Arlan, level 30, 44,921 of 47,400 XP', 'Going back to his body']


@pytest.mark.parametrize('line,said', [
    ('Fight check for Thistlefur Avenger L24: TAKE: Thistlefur Avenger L24 (1 of at most 2) at 100% health, 83% mana',
     'Pulling Thistlefur Avenger level 24 (1 in that fight) at 100% health and 83% mana'),
    ('Defensive Frostbolt: observed target HP 583->382', 'Frostbolt hit: 583 to 382 health'),
    ('Emergency health potion: observed resource 210->523', 'Drank a healing potion: 210 to 523 health'),
    ('Healer in the fight: sheeping Thistlefur Shaman 0xF130000F54002DAA; killing Thistlefur Pathfinder '
     '0xF130000F56002DB7 first', 'Healer in the fight: sheeping Thistlefur Shaman; killing Thistlefur Pathfinder first'),
    ('Session supervising interruption: Defense lost player identity, telemetry or input focus', 'He died'),
    ('Priority 1 Stay alive: Escape critical danger (health 48%; potion 46 in the bags, cooling down; bandage in bags; '
     'attacker melee; root or control, back away)', 'In danger: health 48%; potion 46 in the bags, cooling down; bandage in bags'),
    ('Something nobody thought of, 12.5y away', 'Something nobody thought of, 12 yards away'),
])
def test_what_happens_is_said_in_ordinary_words(line, said):
    assert PlainLog().line(line) == said


def test_a_walk_and_a_repeat_are_said_once_in_a_while():
    clock = [0.]
    log = PlainLog(now=lambda: clock[0])
    walk = 'Action: navigating waypoint 3/38 XYZ (1.0,2.0,3.0) toward goal (4.0,5.0,6.0); {}y away'
    assert log.line(walk.format('371.7')) == 'Walking, 372 yards to go'
    assert log.line(walk.format('360.0')) is None and log.line('WoW is back') and log.line('WoW is back') is None
    clock[0] = 61.
    assert log.line(walk.format('60.0')) == 'Walking, 60 yards to go' and log.line('WoW is back')


def test_the_details_keep_everything(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(console_log, '_run_log', None)
    path = console_log.start_run_log(tmp_path, version='1', stamp='x', force=True)
    try:
        console_log.log_console('Calibrating D-turn using verified live facing')
        path = console_log.set_run_log_identity('Arlan', 'MAGE', 26) or path
        console_log.log_console('Defensive Frostbolt: observed target HP 583->382')
    finally:
        console_log.stop_run_log()
    said = open(path, encoding='utf-8').read()
    kept = (tmp_path/'details'/re.split(r'[\\/]', path)[-1]).read_text('utf-8')
    assert 'D-turn' not in said and 'Frostbolt hit: 583 to 382 health' in said
    assert 'D-turn' in kept and 'observed target HP 583->382' in kept
    assert 'D-turn' not in capsys.readouterr().err
    assert len(list((tmp_path/'details').iterdir())) == 1
