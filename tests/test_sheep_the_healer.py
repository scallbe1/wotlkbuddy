"""Operator rule: in a fight of two or more, sheep the healer, kill the rest."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat import crowd_control as cc
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.game.types import Vec3

FRIAR = Enemy('friar', 1538, 'Scarlet Friar', Vec3(0, 0, 0), 10, 'normal', 186)
NEOPHYTE = Enemy('neo', 1539, 'Scarlet Neophyte', Vec3(5, 0, 0), 10, 'normal', 186)
VANGUARD = Enemy('van', 1540, 'Scarlet Vanguard', Vec3(8, 0, 0), 10, 'normal', 198)


def run(monkeypatch, primary, candidates, usable=True):
    calls, logs = [], []
    state = NS(player=NS(in_combat=True, target_guid=primary.guid), target_auras=())
    monkeypatch.setattr(cc, 'select_exact', lambda s, e, **k: (calls.append(('select', e.guid)),
                        NS(player=NS(in_combat=True, target_guid=e.guid, dead=False), target_auras=(), action_spells=()))[1])
    monkeypatch.setattr(cc, 'exact_hostile', lambda s, e: s.player.target_guid == e.guid)
    monkeypatch.setattr(cc, 'control_action', lambda s, e, r, d=None: object() if usable else None)
    monkeypatch.setattr(cc, 'control_rejection', lambda *a: 'not ready')
    monkeypatch.setattr(cc, 'reactive_cast', lambda s, kill, sheep, rule, **k: calls.append(('sheep', sheep.guid, 'kill', kill.guid)) or s)
    cc.sheep_the_healer(state, primary, candidates, (NS(spell='Polymorph', aura='Polymorph'),), driver=None,
                        fresh=None, log=logs.append)
    return calls, logs


def test_friar_and_neophyte_sheeps_the_friar_and_kills_the_neophyte(monkeypatch):
    calls, logs = run(monkeypatch, NEOPHYTE, (FRIAR,))
    assert ('sheep', 'friar', 'kill', 'neo') in calls
    assert 'sheeping Scarlet Friar' in logs[-1]


def test_targeting_the_friar_still_kills_the_other_one(monkeypatch):
    calls, _ = run(monkeypatch, FRIAR, (NEOPHYTE, VANGUARD))
    assert calls[-1][:2] == ('sheep', 'friar') and calls[-1][3] in ('neo', 'van')


def test_no_healer_is_left_to_the_older_rules(monkeypatch):
    calls, _ = run(monkeypatch, NEOPHYTE, (VANGUARD,))
    assert not any(c[0] == 'sheep' for c in calls)


def test_sheep_not_ready_kills_the_other_and_says_why(monkeypatch):
    calls, logs = run(monkeypatch, FRIAR, (NEOPHYTE,), usable=False)
    assert calls[-1] == ('select', 'neo')
    assert 'Polymorph is not usable' in logs[-1]


def test_a_wounded_healer_may_still_be_sheeped():
    assert cc.control_worthy(NS(health=90, max_health=186, entry_id=1538))
    assert not cc.control_worthy(NS(health=90, max_health=186, entry_id=1539))
