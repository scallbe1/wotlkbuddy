"""At critical health every fight uses the same escape ladder, and says so."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat import class_runtime, survival


def state(health=30, in_combat=True, dead=False, target='0xF1', entry=1501):
    return NS(player=NS(health=health, max_health=100, in_combat=in_combat, dead=dead,
                        target_guid=target),
              combat_target=NS(entry_id=entry))


def options(monkeypatch, *, critical=True, potion=None, bandage=None):
    monkeypatch.setattr(survival, 'recovery_needed', lambda _s: critical)
    monkeypatch.setattr(survival, 'ready_healing_potion', lambda _s: potion)
    monkeypatch.setattr(survival, 'bandage_slot', lambda _s: bandage)


def test_critical_needs_a_live_fight(monkeypatch):
    options(monkeypatch)
    assert survival.critical(state())
    assert not survival.critical(state(in_combat=False))
    assert not survival.critical(state(dead=True))
    options(monkeypatch, critical=False)
    assert not survival.critical(state())


def test_report_names_each_option(monkeypatch):
    options(monkeypatch, potion=(0, 1, 118, 2), bandage=(0, 2))
    text = survival.ladder_report(state(health=27))
    assert 'health 27%' in text and 'potion ready' in text and 'bandage in bags' in text
    assert 'attacker melee' in text
    options(monkeypatch)
    monkeypatch.setattr(survival.mob_roles, 'is_caster', lambda _e: True)
    text = survival.ladder_report(state())
    assert 'potion none in the bags' in text and 'caster, so no root' in text


def test_ladder_is_logged_once_per_attacker(monkeypatch):
    options(monkeypatch)
    lines, driver = [], NS()
    survival.announce(state(target='A'), driver, lines.append)
    survival.announce(state(target='A'), driver, lines.append)
    survival.announce(state(target='B'), driver, lines.append)
    assert len(lines) == 2
    assert lines[0].startswith('Priority 1 Stay alive: Escape critical danger (health 30%')


class Tactics:
    def __init__(self):
        self.calls = []

    def reactive_control_and_kite(self, s, **_):
        self.calls.append('full ladder')
        return s

    def frost_kite(self, s, **_):
        self.calls.append('root only')
        return s


def test_fights_the_bot_starts_escalate_at_critical_health(monkeypatch):
    tactics = Tactics()
    monkeypatch.setattr(class_runtime, 'combat_tactics', lambda _s: tactics)
    lines, driver = [], NS()
    options(monkeypatch, critical=False)
    class_runtime.apply_tactics(state(health=80), driver=driver, log=lines.append)
    options(monkeypatch, critical=True)
    class_runtime.apply_tactics(state(health=30), driver=driver, log=lines.append)
    class_runtime.apply_tactics(state(health=30), reactive=True, driver=driver, log=lines.append)
    assert tactics.calls == ['root only', 'full ladder', 'full ladder']
    assert len(lines) == 1


def test_recovering_above_critical_rearms_the_report(monkeypatch):
    tactics = Tactics()
    monkeypatch.setattr(class_runtime, 'combat_tactics', lambda _s: tactics)
    lines, driver = [], NS()
    options(monkeypatch, critical=True)
    class_runtime.apply_tactics(state(), driver=driver, log=lines.append)
    options(monkeypatch, critical=False)
    class_runtime.apply_tactics(state(health=90), driver=driver, log=lines.append)
    options(monkeypatch, critical=True)
    class_runtime.apply_tactics(state(), driver=driver, log=lines.append)
    assert len(lines) == 2
