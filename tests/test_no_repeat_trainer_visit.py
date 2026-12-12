"""Live 20261212-145837: a follow-up quest sent Tras 524y to Cain Firesong
although level 18 training had already been checked with nothing outstanding."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing import session_training as T
from wotlkbuddy.questing.training_goals import TrainingGoal

GOAL = TrainingGoal(18, 49000, 33, (), 'Cain Firesong', 2128, 0, (2256.8, 233.2, 41.2), 0.)


def run(monkeypatch, **args):
    state = NS(player=NS(level=18, guid='g'))
    monkeypatch.setattr(T, 'training_priority', lambda a, **k: (state, GOAL, False))
    monkeypatch.setattr(T, 'missing_frost_requires_check', lambda *a: False)
    monkeypatch.setattr(T, 'rank_training_due', lambda *a: False)
    visits, logs = [], []
    monkeypatch.setattr(T, 'visit_and_train', lambda **k: visits.append(1))
    monkeypatch.setattr(T, 'equip_mage_upgrades', lambda **k: None)
    try:
        T.execute_training_phase(NS(only='train', **args), quest_profile=None, profiles_root=None,
            cap=lambda: NS(gear_scan_complete=False), driver=NS(), location=None, pid=1,
            nav=None, db=None, hud=None, set_native_status=None,
            serialize_vendor_sale=None, report={}, log=logs.append)
    except (AttributeError, TypeError):
        pass  # got past the skip into the funding path; fakes stop there
    return visits, logs


def test_a_session_follow_up_honours_the_level_audit(monkeypatch):
    visits, logs = run(monkeypatch, _session_identity={'guid': 'g'})
    assert not visits and any('already trained' in line and 'no trainer visit' in line for line in logs)


def test_an_explicit_training_run_still_opens_the_trainer(monkeypatch):
    _, logs = run(monkeypatch)
    assert not any('no trainer visit' in line for line in logs)
