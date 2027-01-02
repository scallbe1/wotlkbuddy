"""Live 20261229-024233, Test of Faith: a leap off a ledge, and he asked for the reward 253 times instead."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestRecord
from wotlkbuddy.questing import leap_quests as L, stuck_exit
from wotlkbuddy.questing.delivery_readiness import can_visit_receiver
from wotlkbuddy.questing.profile import OrderStep
from wotlkbuddy.questing.scout_quests import only_the_place_left, scout_places

PLACE = scout_places()[1149]
FAITH = QuestRecord(1149, 26, False, 'Test of Faith')
DORN = L.leaps()[1149].route[0]


def test_it_is_not_finished_because_the_journal_lists_nothing():
    step = OrderStep('turnin', quest_id=1149, name='Test of Faith', entry=2986, npc_name='Dorn Plainstalker', supported=True)
    profile = NS(steps=(step,), quests=())
    assert not can_visit_receiver(profile, FAITH) and only_the_place_left(FAITH)
    leapt = QuestRecord(1149, 26, True, 'Test of Faith')
    assert can_visit_receiver(profile, leapt) and not only_the_place_left(leapt)


class Ledge:
    """Planks from x -4908 to `end`, 100 yards up; the place hangs beside them; the ground 50 below zero."""

    def __init__(self, monkeypatch, end, blink=True):
        self.at, self.end, self.down, self.dead, self.done, self.keys = Vec3(-4905., -1600., 100.), end, 0., False, False, []
        monkeypatch.setattr('wotlkbuddy.combat.blink.ready_blink', lambda s: blink or None)
        monkeypatch.setattr('wotlkbuddy.combat.mage_tactics.backward_pulse', self.run)
        self.driver = NS(keyboard=None, chat=self.keys.append, cast_blink=self.blink,
                         emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)

    def run(self, driver, sleep, seconds, direction):
        self.pass_time(seconds+.05, 7.*seconds)

    def pass_time(self, seconds, ahead=0.):
        x, z = self.at.x-ahead, self.at.z
        if x < self.end and not self.dead:
            self.down += 19.3*seconds
            z -= self.down*seconds
        if z <= -50.:
            self.dead, z = self.dead or self.down > 51., -50.  # a fall of 69 yards kills
        self.at = Vec3(x, -1600., z)
        self.done = self.done or self.at.distance_to(PLACE.position) <= PLACE.reach

    def blink(self, state):
        self.keys.append('blink')
        self.down = 0.

    def cap(self):
        return NS(player=NS(dead=self.dead), quests=(NS(quest_id=1149, complete=self.done),))

    def leap(self):
        return L.leap(FAITH, PLACE, position=lambda s: NS(position=self.at, map_id=1), cap=self.cap, driver=self.driver,
                      nav=NS(nearest_point=lambda m, p: Vec3(p.x, p.y, -50.)), log=self.keys.append,
                      face=lambda point, **k: self.cap(), sleep=self.pass_time)


def test_he_runs_off_the_ledge_and_a_blink_breaks_the_fall(monkeypatch):
    ledge = Ledge(monkeypatch, end=-4910.)
    assert ledge.leap() is True
    assert '/cast Slow Fall' in ledge.keys and ledge.keys.count('blink') == 1 and not ledge.dead


def test_where_the_planks_reach_the_place_he_stays_on_them(monkeypatch):
    ledge = Ledge(monkeypatch, end=-4990.)
    assert ledge.leap() is True and ledge.at.z == 100.


def test_from_anywhere_else_he_takes_it_again(monkeypatch):
    did, at = [], [DORN]
    monkeypatch.setattr('wotlkbuddy.questing.escort.abandon', lambda giver, **k: did.append(('drop', giver.title)))
    monkeypatch.setattr('wotlkbuddy.questing.escort.accept', lambda giver, **k: did.append(('take', giver.npc_entry)))

    def up(seconds):
        at[0] = Vec3(-4908., -1602., 100.)
    kw = dict(position=lambda s: NS(position=at[0], map_id=1), profile=None, cap=lambda: None, driver=None, nav=None,
              db=None, pid=1, log=lambda _: None)
    beside_dorn, up_there = NS(position=DORN, map_id=1), NS(position=Vec3(-4908., -1602., 100.), map_id=1)
    assert not L.on_the_ledge(beside_dorn, PLACE) and L.on_the_ledge(up_there, PLACE)
    assert L.starts_at(1149, PLACE, beside_dorn) == DORN and L.starts_at(1149, PLACE, up_there) == PLACE.position
    L.take_it_again(FAITH, PLACE, sleep=up, **kw)
    assert did == [('drop', 'Test of Faith'), ('take', 2986)]
    at[0], clock = DORN, [0.]
    with pytest.raises(Exception, match='did not send him up'):
        L.take_it_again(FAITH, PLACE, sleep=lambda s: clock.__setitem__(0, clock[0]+s), now=lambda: clock[0], **kw)


def test_a_refused_hand_in_is_not_asked_for_again_and_again():
    state = NS(player=NS(guid='me', dead=False, in_combat=False), quests=())
    driver, deferrals = NS(), {}
    refuse = lambda text='Quest 7 turn-in not confirmed: reward_not_open': stuck_exit.note_refusal(
        state, Exception(text), driver=driver, quest_id=7, deferrals=deferrals, log=lambda _: None, now=lambda: 0.)
    assert not refuse() and not deferrals and not refuse('attacked on the way')
    assert not refuse(), 'another reason in between'
    assert refuse() and deferrals['me', 7] == 3600.
    assert refuse() and deferrals['me', 7] == 7200.
    gone = lambda yards: refuse(f'Remote turn-in destination {yards} not corroborated')
    assert not gone(2305.1) and gone(2301.9), 'the same words, whatever the yards'


def test_every_fixed_command_in_the_code_may_be_typed():
    """Live 20261229-150602: '/cast Slow Fall' was not on the list; the run ended on the ledge."""
    import re
    from pathlib import Path
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    source = Path(L.__file__).resolve().parents[1]
    commands = {m[1] for f in source.rglob('*.py')
                for m in re.finditer(r"""\.chat\(\s*'(/(?:cast|click|run|start|stop|target|clear)[^'{]*)'\s*\)""", f.read_text('utf-8'))}
    assert '/cast Slow Fall' in commands and len(commands) > 15
    for command in sorted(commands-{'/targetenemy'}):       # that one is a key
        typed = []
        keyboard = KeyboardQuestInput.__new__(KeyboardQuestInput)
        keyboard._tap = lambda code, **k: typed.append(code)
        keyboard.chat(command)
        assert len(typed) == len(command)+2, command
