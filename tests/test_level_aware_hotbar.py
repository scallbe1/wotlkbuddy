"""Level-aware probes for the actual mage hotbar reconciler."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat.mage_hotbar import (
    eligible_mage_actions, reconcile_mage_hotbar,
)


@pytest.mark.parametrize('level,expected', [
    (1, {'Fireball', 'Frost Armor'}),
    (4, {'Fireball', 'Frost Armor', 'Frostbolt'}),
    (6, {'Fireball', 'Frost Armor', 'Frostbolt',
         'Fire Blast'}),
    (8, {'Fireball', 'Frost Armor', 'Frostbolt',
         'Fire Blast', 'Arcane Intellect', 'Polymorph'}),
    (10, {'Fireball', 'Frost Armor', 'Frostbolt',
          'Fire Blast', 'Arcane Intellect', 'Polymorph',
          'Frost Nova'}),
])
def test_level_eligible_spell_catalog(level, expected):
    assert set(eligible_mage_actions(level)) == expected


def test_fresh_mage_probes_only_eligible_spells():
    commands = []
    counter = 0
    bar = ((2, 'spell', 133, 'Fireball'), (3, 'spell', 168, 'Frost Armor'))
    rows = tuple(NS(view='base', button=i, digit_bound=True) for i in range(1, 11))
    driver = NS(chat=commands.append, emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    def capture():
        nonlocal counter
        counter += 1
        last = commands[-1] if commands else ''
        name = last.removeprefix('/wbtability ') if last.startswith('/wbtability ') else ''
        spell_id = {'Fireball': 133, 'Frost Armor': 168}.get(name)
        probe = NS(name=name, spell_id=spell_id) if spell_id else None
        return NS(sequence=counter, truncated=False, player=NS(
            guid='fresh', level=1, dead=False, in_combat=False),
            resources=NS(class_token='MAGE'), actionbar_page=1,
            raw_action_slots=rows, visible_hotbar=bar, spellbook_probe=probe,
            spellbook_diagnostic=None)
    assert reconcile_mage_hotbar(capture=capture, driver=driver, sleep=lambda _: None) == ()
    assert commands == ['/wbtbar inspect', '/wbtability Fireball', '/wbtability Frost Armor']
    assert driver.missing_frost_spells == set()


def test_remove_food_drink_and_conjuration_but_preserve_other_items():
    from wotlkbuddy.combat.mage_hotbar import cleanup_plan
    rows=((1,'spell',133,'Fireball'),(2,'spell',5504,'Conjure Water'),
          (3,'spell',587,'Conjure Food'),(4,'fooddrink',5350,'Conjured Water'),
          (5,'fooddrink',5349,'Conjured Muffin'),(6,'item',0,''),(7,'macro',0,''))
    assert cleanup_plan(rows,set(range(1,11)))==[
        (2,5504,'Conjure Water'),(3,587,'Conjure Food'),
        (4,5350,'Conjured Water'),(5,5349,'Conjured Muffin')]
