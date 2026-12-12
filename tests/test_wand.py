"""Wands: scanned in the ranged slot, equipped like cloth, and shot in combat."""
from dataclasses import replace
from unittest.mock import Mock

from test_defensive_readiness import snap as fight
from test_postquest_v021 import snap, Clock, Driver
from wotlkbuddy.live.codec import BagArmor, EquippedArmor, parse_payload
from wotlkbuddy.questing.defense import defend_against_aggro
from wotlkbuddy.questing.gear import best_cloth_upgrade, equip_mage_upgrades


def test_wand_row_and_dps_stat_parse():
    raw = (b'P\tAarr\t0x000000000000025F\t18\t362\t362\t0\t0\t0.5\t0.6\t2\t12\tSilverpine\t\t\n'
           b'S\t966\t966\t8\t16\t100\t0\t81\tMAGE\tScourge\n'
           b'U\t0\t2\t5207\t18\t20\t15\t110\t1\tOpaque Wand\tDPS11\nW\t16\t35\t2\t0\nZ\t1\n')
    state = parse_payload(raw, 1)
    wand = next(i for i in state.bag_armor if i.item_id == 5207)
    assert wand.inventory_slot == 18 and wand.stats == 'DPS11'


def test_wand_fills_the_empty_ranged_slot_without_a_weapon_swap_check():
    wand = BagArmor(0, 2, 5207, 18, 20, 1, 110, True, 'Opaque Wand', 'DPS11')
    before = snap(gear_scan_complete=True, weapon_swap_safe=False, bag_armor=(wand,),
                  equipped_armor=(EquippedArmor(16, 35, 2, 0),))
    assert best_cloth_upgrade(before) == wand
    after = replace(before, bag_armor=(), equipped_armor=(
        EquippedArmor(16, 35, 2, 0), EquippedArmor(18, 5207, 20, 110)))
    assert best_cloth_upgrade(after) is None
    clock, driver, done = Clock(), Driver(), {'seq': 0, 'worn': False}

    def capture():
        done['seq'] += 1
        return replace(after if done['worn'] else before, sequence=done['seq'])

    def chat(command):
        if command == '/run EquipItemByName(5207,18)':
            done['worn'] = True
    driver.on_chat = chat
    assert equip_mage_upgrades(capture=capture, driver=driver, now=clock.now, sleep=clock.sleep) == (5207,)


def test_out_of_spells_with_a_wand_shoots_instead_of_swinging_the_staff():
    driver = type('D', (), {})()
    driver.chat, driver.cast_action_spell, driver.cast_fireball = Mock(), Mock(), Mock()
    driver.emergency_stop_requested = lambda: False
    driver.wow_is_foreground = lambda: True
    def armed(seq, combat=True):
        state = fight(seq, combat)
        state.equipped_armor = (EquippedArmor(18, 5207, 20, 110),)
        return state
    samples = iter([armed(2), armed(3), armed(4), armed(5, False)])
    defend_against_aggro(initial=armed(1), capture=lambda: next(samples), driver=driver,
                         sleep=lambda _: None)
    driver.chat.assert_called_once_with('/cast Shoot')


def test_real_keyboard_allowlist_accepts_wand_commands():
    # Live 20261212-212708: the wand was found, then the real chat allowlist
    # refused '/run EquipItemByName(...,18)' and stopped the run.
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    typed = []
    driver._tap = lambda *a, **k: typed.append(a)
    for command in ('/run EquipItemByName(5207,18)', '/cast Shoot',
                    '/wbtequip 0 2 5207 18', '/wbtequipconfirm 1 5207 18'):
        typed.clear()
        driver.chat(command)
        assert typed, command
