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
    # Live trainer window, 20261214: 'service 2: Blink, cost=1800c,
    # required level=20'. Until it was a managed action the reconciler
    # treated a bound Blink as an unmanaged spell and cleared it.
    # Icy Veins is the 11th point of the Frost order, spent by level 20, and
    # Arcane Explosion left the bar on 20261215: added for the Rift Spawns and
    # never once cast, so its slot went to a spell he uses.
    (19, {'Fireball', 'Frost Armor', 'Frostbolt', 'Fire Blast',
          'Arcane Intellect', 'Polymorph', 'Frost Nova'}),
    (20, {'Fireball', 'Frost Armor', 'Frostbolt', 'Fire Blast',
          'Arcane Intellect', 'Polymorph', 'Frost Nova',
          'Blink', 'Icy Veins', 'Blizzard'}),
    # The operator 20261225: Counterspell on the bar instead of Attack.
    (24, {'Fireball', 'Frost Armor', 'Frostbolt', 'Fire Blast',
          'Arcane Intellect', 'Polymorph', 'Frost Nova',
          'Blink', 'Icy Veins', 'Blizzard', 'Counterspell'}),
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


def test_counterspell_takes_the_button_attack_stood_on():
    """His bar on 20261225: ten full buttons, Attack on the first."""
    names = ('Attack', 'Fireball', 'Frost Armor', 'Arcane Intellect', 'Frostbolt', 'Fire Blast', 'Polymorph',
             'Frost Nova', 'Icy Veins', 'Blink')
    ids = {n: 100+i for i, n in enumerate((*names, 'Counterspell'))}
    bar, commands, count = {i: ('spell', ids[n], n) for i, n in enumerate(names, 1)}, [], [0]

    def chat(command):
        commands.append(command)
        word = command.split(' ')
        if word[:2] == ['/wbtbar', 'clear']:
            bar[int(word[2])] = ('empty', 0, '')
        elif word[:2] == ['/wbtbar', 'put']:
            bar[int(word[2])] = ('spell', int(word[3]), next(n for n, i in ids.items() if i == int(word[3])))

    def capture():
        count[0] += 1
        name = commands[-1].removeprefix('/wbtability ') if commands and '/wbtability' in commands[-1] else ''
        return NS(sequence=count[0], truncated=False, player=NS(guid='me', level=25, dead=False, in_combat=False),
                  resources=NS(class_token='MAGE'), actionbar_page=1, blizzard_bar_slot=11, action_spells=(),
                  raw_action_slots=tuple(NS(view='base', button=i, action_index=i, digit_bound=True,
                                            kind=bar[i][0], action_id=bar[i][1]) for i in bar),
                  visible_hotbar=tuple((i, *bar[i]) for i in bar), spellbook_diagnostic=None,
                  spellbook_probe=NS(name=name, spell_id=ids[name]) if name in ids else None)
    driver = NS(chat=chat, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    assert reconcile_mage_hotbar(capture=capture, driver=driver, sleep=lambda _: None) == (
        'removed Attack', 'added Counterspell')
    assert bar[1] == ('spell', ids['Counterspell'], 'Counterspell')
    assert [bar[i][2] for i in range(2, 11)] == list(names[1:])


def test_remove_food_drink_and_conjuration_but_preserve_other_items():
    from wotlkbuddy.combat.mage_hotbar import cleanup_plan
    rows=((1,'spell',133,'Fireball'),(2,'spell',5504,'Conjure Water'),
          (3,'spell',587,'Conjure Food'),(4,'fooddrink',5350,'Conjured Water'),
          (5,'fooddrink',5349,'Conjured Muffin'),(6,'item',0,''),(7,'macro',0,''))
    assert cleanup_plan(rows,set(range(1,11)))==[
        (2,5504,'Conjure Water'),(3,587,'Conjure Food'),
        (4,5350,'Conjured Water'),(5,5349,'Conjured Muffin')]


def test_a_bound_blink_is_not_swept_off_the_bar_as_an_unmanaged_spell():
    """cleanup_plan clears spells it does not manage, which is right for
    Conjure Water and was wrong for the escape spell he just bought. The
    decision keys on the name, so no spell id is needed here."""
    from wotlkbuddy.combat.mage_hotbar import cleanup_plan
    rows=((1,'spell',133,'Fireball'),(2,'spell',0,'Blink'),
          (3,'spell',5504,'Conjure Water'))
    assert cleanup_plan(rows,set(range(1,11)))==[(3,5504,'Conjure Water')]


def test_a_bound_icy_veins_is_not_swept_off_the_bar_as_an_unmanaged_spell():
    """He spent the eleventh point of the Frost order on it by level 20, and
    the bar audit deleted it for not being managed -- which is how a spell he
    owns became invisible."""
    from wotlkbuddy.combat.mage_hotbar import cleanup_plan
    rows=((1,'spell',133,'Fireball'),(2,'spell',0,'Icy Veins'),
          (3,'spell',5504,'Conjure Water'))
    assert cleanup_plan(rows,set(range(1,11)))==[(3,5504,'Conjure Water')]


def test_arcane_explosion_on_the_bar_is_swept_once_the_bot_stops_managing_it():
    """The removal is deliberate: the addon clears any bar spell the profile
    no longer manages, and the freed button is where Icy Veins and Blink go."""
    from wotlkbuddy.combat.mage_hotbar import cleanup_plan
    rows=((1,'spell',133,'Fireball'),(2,'spell',42842,'Arcane Explosion'))
    assert cleanup_plan(rows,set(range(1,11)))==[(2,42842,'Arcane Explosion')]
