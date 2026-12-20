"""A committed quest is not abandoned for a walk to other quest givers."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing import local_offers


def run(args, state, monkeypatch):
    called = []
    monkeypatch.setattr(local_offers, 'collect_profile_offers', lambda **kw: called.append(kw) or {})
    report, logs = {}, []
    local_offers.run_offer_phase(args, profile=None, location=None, cap=lambda: state, driver=None,
                                 nav=None, db=None, pid=1, hud=None, set_native_status=None,
                                 report=report, log=logs.append)
    return called, logs


def test_catch_up_waits_while_ivar_is_the_goal(monkeypatch):
    """Live: after clearing the front of Ivar's house, the catch-up walked him
    227 yards to Deathstalker Erland."""
    state = NS(player=NS(guid='me', level=16), quests=(NS(quest_id=425, title='Ivar the Foul'),))
    args = NS(only='quests', _goal_memory={'me': {'quest_id': 425, 'kind': 'objective', 'level': 16,
                                                   'announced': set()}})
    called, logs = run(args, state, monkeypatch)
    assert called == [] and logs == ["Walking to other quest givers waits: finishing 'Ivar the Foul' first"]


def test_catch_up_runs_once_the_goal_is_handed_in(monkeypatch):
    state = NS(player=NS(guid='me', level=16), quests=())
    args = NS(only='quests', _goal_memory={'me': {'quest_id': 425, 'kind': 'objective', 'level': 16,
                                                   'announced': set()}})
    called, _ = run(args, state, monkeypatch)
    assert len(called) == 1
