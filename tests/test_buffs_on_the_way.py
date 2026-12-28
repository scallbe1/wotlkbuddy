"""Live 20261228-221810: Frost Armor and Arcane Intellect ran out on the road and stayed out."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat import mage_buffs, mage_supplies


def snap(mana=1600, armor=False, intellect=False, fighting=False):
    return NS(player=NS(in_combat=fighting, dead=False), resources=NS(mana=mana, max_mana=1842),
              mage_buffs=NS(knows_frost_armor=True, armor_active=armor, knows_intellect=True, intellect_active=intellect))


def after_a_fight(monkeypatch, state, *, rested=None, cast=None):
    steps = []

    def rest(*, initial, **k):
        steps.append('rest')
        return rested or initial

    def buff(*, state, **k):
        steps.append('buffs')
        return cast or snap(armor=True, intellect=True)
    monkeypatch.setattr(mage_supplies, '_rest_after_encounter', rest)
    monkeypatch.setattr(mage_buffs, 'maintain_travel_buffs', buff)
    end = mage_supplies.recover_after_encounter(
        initial=state, capture=None, driver=None, defend=lambda s: steps.append('fight') or snap(armor=True, intellect=True))
    return steps, end


def test_what_ran_out_is_renewed_before_he_drinks(monkeypatch):
    steps, end = after_a_fight(monkeypatch, snap(armor=True))
    assert steps == ['buffs', 'rest'] and end.mage_buffs.intellect_active


def test_nothing_is_cast_while_both_are_on(monkeypatch):
    assert after_a_fight(monkeypatch, snap(armor=True, intellect=True))[0] == ['rest']


def test_without_mana_for_it_the_drink_comes_first(monkeypatch):
    steps, _ = after_a_fight(monkeypatch, snap(300), rested=snap(1800), cast=snap(300))
    assert steps == ['buffs', 'rest', 'buffs']


def test_an_enemy_that_comes_meanwhile_is_fought(monkeypatch):
    assert after_a_fight(monkeypatch, snap(), cast=snap(fighting=True))[0] == ['buffs', 'fight', 'rest']
