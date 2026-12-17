from types import SimpleNamespace as NS

from wotlkbuddy.combat import crowd_control as cc
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import PullPlan

VACHON = NS(guid='v', entry=1664, name='Captain Vachon', level=11, classification='normal',
            health=222, position=Vec3(2146.5, -528.4, 81.8))
FRIAR = NS(guid='f', entry=1538, name='Scarlet Friar', level=9, classification='unknown',
           health=166, position=Vec3(2143.6, -530.0, 81.8))


def state():
    return NS(player=NS(level=11, health=192, max_health=192, dead=False, in_combat=False),
              resources=NS(mana=520, max_mana=520))


def test_a_required_healer_pair_opens_with_reactive_control_after_two_failed_setups(monkeypatch):
    denied = PullPlan(False, (VACHON, FRIAR), 'healer pack requires verified control')
    monkeypatch.setattr(cc, 'controlled_healer_pull', lambda s, *a, **k: (s, denied))
    driver = NS()
    plan = PullPlan(True, (VACHON, FRIAR), 'x')
    args = dict(driver=driver, awareness=None, quest_entries=(1664,), log=lambda _: None)
    _, first = cc.prepare_healer_pull(state(), plan, VACHON, **args)
    assert not first.allowed
    _, second = cc.prepare_healer_pull(state(), plan, VACHON, **args)
    assert second.allowed and second.reason == 'required healer pair; reactive control'


def test_not_for_an_optional_pair_or_low_mana():
    plan = PullPlan(True, (VACHON, FRIAR), 'x')
    assert not cc.required_pair_bearable(state(), plan, VACHON, NS(), ())
    low = state()
    low.resources.mana = 300
    assert not cc.required_pair_bearable(low, plan, VACHON, NS(), (1664,))


def test_a_named_objective_opens_at_once_and_the_far_ring_is_not_its_pack(monkeypatch):
    # Live 20261217-232720: corridor cleared, Vachon and his Friar 26.7 yards
    # away, Scarlets across the ring counted in, refused, then deferred.
    far = NS(guid='r', entry=1537, name='Scarlet Zealot', level=9, classification='normal',
             health=176, position=Vec3(2120.0, -500.0, 81.8))
    plan = PullPlan(True, (VACHON, FRIAR, far), 'x')
    denied = PullPlan(False, plan.enemies, 'healer pack requires verified control')
    monkeypatch.setattr(cc, 'controlled_healer_pull', lambda s, *a, **k: (s, denied))
    driver = NS(named_objective=(1664, None))
    notes = []
    _, result = cc.prepare_healer_pull(state(), plan, VACHON, driver=driver, awareness=None,
                                       quest_entries=(1664,), log=notes.append)
    assert result.allowed and {e.guid for e in result.enemies} == {'v', 'f'}


def test_after_a_blocked_polymorph_the_objective_is_selected_again(monkeypatch):
    # Live 20261217-234833: the Friar stayed selected after 'Target not in
    # line of sight', and the engagement restarted seven times.
    plan = PullPlan(True, (VACHON, FRIAR), 'x')
    denied = PullPlan(False, plan.enemies, 'healer pack requires verified control')
    monkeypatch.setattr(cc, 'controlled_healer_pull', lambda s, *a, **k: (s, denied))
    picked = []

    def select(s, enemy, **k):
        picked.append(enemy.guid)
        s.player.target_guid = enemy.guid
        return s
    monkeypatch.setattr(cc, 'select_exact', select)
    current = state()
    current.player.target_guid = 'f'
    _, result = cc.prepare_healer_pull(current, plan, VACHON, driver=NS(named_objective=(1664, None)),
                                       awareness=NS(_fresh=None), quest_entries=(1664,),
                                       log=lambda _: None)
    assert result.allowed and picked == ['v'] and current.player.target_guid == 'v'
