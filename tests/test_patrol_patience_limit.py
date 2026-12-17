"""Patrol patience is tried, then the fight is taken.

Live Arlan 20261217-012941: 'Wanted: Maggot Eye' selected the quest creature
33.2 yards away and 3.3 yards above -- inside the building -- then logged
'Patrol moving near selected guard; watching from current firing position for
an isolated pull' and re-entered that wait for twelve cycles. A stationary
quest NPC is not going to walk out, and every creature nearby was ordinary.
"""
from types import SimpleNamespace as NS

import wotlkbuddy.questing.pull_windows as pw
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.pull_windows import observe_patrol_window


def creature(guid, *, x=0., y=0., entry=1753, level=10, health=100):
    return NS(guid=guid, entry=entry, name='Maggot Eye', level=level,
              classification='normal', health=health, max_health=health,
              position=Vec3(x, y, 0.), dead=False, attackable=True, reaction=2)


def state(chosen):
    return NS(player=NS(guid='mage', in_combat=False, dead=False, level=10,
                        health=177, max_health=177, target_guid=chosen.guid),
              combat_target=NS(entry_id=chosen.entry, attackable=True, dead=False,
                               health=chosen.health, reaction=2))


class Survey:
    """The target stands still; the add keeps walking past it."""

    def __init__(self, chosen, add):
        self.chosen, self.add, self.tick = chosen, add, 0

    def __call__(self, current, where, probe=False):
        self.tick += 1
        add = creature(self.add.guid, x=self.add.position.x + self.tick * 1.5,
                       y=self.add.position.y, entry=1520)
        return current, (self.chosen, add), ()


def call(memory, chosen, add):
    survey = Survey(chosen, add)
    awareness = NS(survey=survey)
    notes = []
    return observe_patrol_window(
        state(chosen), chosen, (chosen, add), NS(position=Vec3(0., 0., 0.), map_id=0),
        awareness=awareness, fresh=lambda s: state(chosen),
        player_position=lambda s: NS(position=Vec3(0., 0., 0.), map_id=0),
        sleep=lambda _: None, log=notes.append, memory=memory), notes


def test_the_first_patrol_wait_is_respected_and_remembered(monkeypatch):
    chosen, add = creature('eye'), creature('add', x=6., y=4.)
    monkeypatch.setattr(pw, 'isolated_window', lambda *a, **k: False)
    memory = {}
    (out, observed, opened), notes = call(memory, chosen, add)
    assert opened is False
    assert observed is None
    assert memory == {'eye': 1}
    assert any('watching from current firing position' in n for n in notes)


def test_patience_is_not_spent_a_third_time_on_the_same_target(monkeypatch):
    """The second budget expiring ends the stall: an isolated pull is taken with
    what is nearby rather than re-watched forever."""
    chosen, add = creature('eye'), creature('add', x=6., y=4.)
    monkeypatch.setattr(pw, 'isolated_window', lambda *a, **k: False)
    memory = {'eye': 1}
    (out, observed, opened), notes = call(memory, chosen, add)
    assert opened is True
    assert observed is not None and len(observed) == 2
    assert memory == {}
    assert any('taking the pull' in n for n in notes)


class Wanderer:
    """A patrol that walks out of view: the watch ends early every time."""

    def __init__(self, chosen):
        self.chosen = chosen

    def __call__(self, current, where, probe=False):
        return current, (self.chosen,), ()


def test_a_patrol_leaving_view_also_spends_patience(monkeypatch):
    # Live 20261217-230938: each watch ended early as the patrol walked in and
    # out of view, so the count never reached two and the stall never ended.
    chosen, add = creature('zealot'), creature('patrol', x=6., y=4.)
    memory = {}
    args = dict(awareness=NS(survey=Wanderer(chosen)), fresh=lambda s: state(chosen),
                player_position=lambda s: NS(position=Vec3(0., 0., 0.), map_id=0),
                sleep=lambda _: None, log=lambda _: None, memory=memory)
    first = NS(position=Vec3(0., 0., 0.), map_id=0)
    _, observed, opened = observe_patrol_window(state(chosen), chosen, (chosen, add), first, **args)
    assert not opened and memory == {'zealot': 1}
    _, observed, opened = observe_patrol_window(state(chosen), chosen, (chosen, add), first, **args)
    assert opened and observed == (chosen,)
