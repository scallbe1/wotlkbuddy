"""Live 20261228-025304: 48 seconds of path questions with a Marine at his back."""
from types import SimpleNamespace as NS

import pytest
from test_herbs_on_the_way import at_briarthorn

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.lookout import LOOKOUT, Lookout, UnderAttack
from wotlkbuddy.navigation.proxy import NavigationProxy


def state(combat=False):
    return NS(player=NS(in_combat=combat, dead=False))


class Watch:
    def __init__(self):
        self.time, self.combat, self.reads = 0., False, 0
        self.lookout = Lookout(lambda: self.time)

    def read(self):
        self.reads += 1
        return state(self.combat)

    def ask(self, seconds):
        self.time += seconds
        self.lookout.check()


def test_an_attack_ends_the_search_until_he_has_looked():
    w = Watch()
    w.lookout.check()                       # nobody has looked at the game yet: nothing to go by
    w.lookout.note(state(), w.read)
    for _ in range(10):
        w.ask(.2)
    assert 1 <= w.reads <= 2                     # not at every question
    w.combat = True
    with pytest.raises(UnderAttack):
        w.ask(.6)
    with pytest.raises(UnderAttack):
        w.ask(.01)                          # whoever swallows it gets no further
    w.lookout.note(state(True), w.read)
    reads = w.reads
    for _ in range(10):
        w.ask(1.)                           # a way back in mid-fight is asked for with open eyes
    assert w.reads == reads


def test_an_unreadable_frame_stops_nothing():
    w = Watch()
    w.lookout.note(state(), lambda: 1/0)
    w.ask(5.)


def test_the_navmesh_is_not_asked_while_he_is_being_hit(monkeypatch):
    nav = NavigationProxy('python', 'dll')
    monkeypatch.setattr(nav, '_start', lambda: pytest.fail('asked'))
    LOOKOUT.attacked = True
    with pytest.raises(UnderAttack):
        nav.plain_path(1, Vec3(0, 0, 0), Vec3(9, 0, 0))


def test_a_herb_without_a_way_is_asked_about_once_not_every_twenty_yards(monkeypatch):
    f = at_briarthorn(monkeypatch, 50)
    del f.g.short_walk
    asked = []

    class Mesh:
        def plain_path(self, map_id, a, b):
            asked.append(1)
            return []

        def find_path(self, *_):
            pytest.fail('no search for a way off a ledge, for a herb')
    f.g.nav = Mesh()
    f.g.on_the_way(f.cap())
    first = len(asked)
    f.g.on_the_way(f.cap())
    assert first and len(asked) == first and not f.picked


def test_an_attack_says_nothing_about_the_herb(monkeypatch):
    f = at_briarthorn(monkeypatch, 50)

    def attacked(*_):
        LOOKOUT.attacked = True
        return False
    f.g.short_walk = attacked
    lines = len(f.logs)
    f.g.on_the_way(f.cap())
    assert len(f.logs) == lines and not f.g.told
