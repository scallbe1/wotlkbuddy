"""Live 20261212-145837: the first talk to a new flight master opened no
verifiable taxi map; the discovery was deferred with no detail."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing import flightpath_discovery as F


def frame(taxi=False, dialog='none'):
    return NS(taxi=NS(visible=taxi, complete=taxi, riding=False), dialog=NS(kind=dialog),
              gossip_services_complete=False, gossip_services=())


def test_talks_again_when_the_first_click_opened_nothing(monkeypatch):
    monkeypatch.setattr(F, 'flightmaster_check', lambda master, owner, driver: (lambda s: s))
    talks, logs = [], []
    frames = iter([frame()]*14 + [frame(taxi=True)])
    opened = F.open_taxi_map(frame(), NS(name='Timothy Cunningham'), capture=lambda: next(frames),
                             driver=NS(interact=lambda: talks.append(1), chat=None), owner='g',
                             sleep=lambda _: None, log=logs.append)
    assert opened.taxi.complete and len(talks) == 2
    assert any('talking again' in line for line in logs)


def test_a_failure_says_what_was_on_screen(monkeypatch):
    monkeypatch.setattr(F, 'flightmaster_check', lambda master, owner, driver: (lambda s: s))
    logs = []
    assert F.open_taxi_map(frame(), NS(name='Timothy Cunningham'), capture=lambda: frame(),
                           driver=NS(interact=lambda: None, chat=None), owner='g',
                           sleep=lambda _: None, log=logs.append) is None
    assert 'on screen: taxi visible=False' in logs[-1]
