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


def test_a_required_healer_pair_opens_with_reactive_control_at_once(monkeypatch):
    """A quest target is not refused once and parked (live 20261218-202500)."""
    denied = PullPlan(False, (VACHON, FRIAR), 'healer pack requires verified control')
    monkeypatch.setattr(cc, 'controlled_healer_pull', lambda s, *a, **k: (s, denied))
    driver = NS()
    plan = PullPlan(True, (VACHON, FRIAR), 'x')
    args = dict(driver=driver, awareness=None, quest_entries=(1664,), log=lambda _: None)
    _, second = cc.prepare_healer_pull(state(), plan, VACHON, **args)
    assert second.allowed and second.reason == 'required pack; reactive control'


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


MELRACHE = NS(guid='m', entry=1665, name='Captain Melrache', level=12, classification='normal',
              health=250, position=Vec3(3080., -560., 126.7))
GUARD_A = NS(guid='a', entry=1660, name='Scarlet Bodyguard', level=8, classification='unknown',
             health=156, position=Vec3(3080.8, -556.3, 126.7))
GUARD_B = NS(guid='b', entry=1660, name='Scarlet Bodyguard', level=8, classification='unknown',
             health=156, position=Vec3(3083., -562., 126.7))


def melrache_state():
    s = NS(player=NS(level=13, health=222, max_health=222, dead=False, in_combat=False),
           resources=NS(mana=591, max_mana=591), action_spells=(NS(name='Polymorph'),),
           combat_target=None)
    return s


def test_melrache_and_two_bodyguards_open_with_reactive_control(monkeypatch):
    """Live 20261218-202500: the trio was refused after the opening sheep lacked sight."""
    denied = PullPlan(False, (MELRACHE, GUARD_A, GUARD_B), 'three-enemy pack requires verified control')
    monkeypatch.setattr(cc, 'controlled_healer_pull', lambda s, *a, **k: (s, denied))
    monkeypatch.setattr(cc, 'control_rules', lambda s, d: (NS(spell='Polymorph'),))
    plan = PullPlan(True, (MELRACHE, GUARD_A, GUARD_B), 'x')
    _, result = cc.prepare_healer_pull(melrache_state(), plan, MELRACHE, driver=NS(), awareness=None,
                                       quest_entries=(1665,), log=lambda _: None)
    assert result.allowed and 'reactive control' in result.reason


def test_a_trio_without_polymorph_or_with_strong_guards_still_waits(monkeypatch):
    monkeypatch.setattr(cc, 'control_rules', lambda s, d: ())
    plan = PullPlan(True, (MELRACHE, GUARD_A, GUARD_B), 'x')
    assert not cc.required_trio_bearable(melrache_state(), plan, MELRACHE, NS(), (1665,))
    monkeypatch.setattr(cc, 'control_rules', lambda s, d: (NS(spell='Polymorph'),))
    strong = NS(**{**vars(GUARD_A), 'level': 12})
    plan = PullPlan(True, (MELRACHE, strong, GUARD_B), 'x')
    assert not cc.required_trio_bearable(melrache_state(), plan, MELRACHE, NS(), (1665,))
