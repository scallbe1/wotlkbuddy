"""The operator, 20261224: 'you arent equipping rings or selling off inventory'."""
from dataclasses import replace

import pytest
from test_postquest_v021 import snap

from wotlkbuddy.live.codec import BagArmor, EquippedArmor, MerchantItem, parse_payload
from wotlkbuddy.questing.gear import best_cloth_upgrade
from wotlkbuddy.questing.interaction import KeyboardQuestInput
from wotlkbuddy.questing.merchant import safe_sale_candidates

WORN = (EquippedArmor(11, 100, 20, 20), EquippedArmor(12, 101, 18, 10))


def ring(slot, item_id, score, inventory_slot=12):
    return BagArmor(0, slot, item_id, inventory_slot, 21, 1, score, True, f'Ring {item_id}', 'SPI2')


def test_a_better_ring_is_worn_and_a_worse_one_sold():
    better, worse = ring(1, 200, 15), ring(2, 201, 5)
    state = snap(gear_scan_complete=True, weapon_swap_safe=True, bag_armor=(better, worse), equipped_armor=WORN)
    assert best_cloth_upgrade(state) == better
    rows = tuple(MerchantItem(0, i, item, 1, 2, 500, 0, False, 'INVTYPE_FINGER') for i, item in ((1, 200), (2, 201)))
    state = replace(state, merchant_items=rows, merchant_scan_complete=True, inventory_sale_scan=True)
    sold = safe_sale_candidates(state, protected_item_ids=frozenset(), require_open=False, protect_upgrades=True)
    assert [i.item_id for i in sold] == [201]


@pytest.mark.parametrize('slot', [2, 11, 12, 13, 14])
def test_every_jewellery_slot_is_read_and_may_be_equipped(slot):
    raw = (b'P\tAarr\t0x000000000000025F\t18\t362\t362\t0\t0\t0.5\t0.6\t2\t12\tSilverpine\t\t\n'
           b'S\t966\t966\t8\t16\t100\t0\t81\tMAGE\tScourge\n'
           + f'U\t0\t2\t5207\t{slot}\t20\t15\t110\t1\tBand\tSPI4\nW\t{slot}\t35\t2\t0\nZ\t1\n'.encode())
    assert parse_payload(raw, 1).bag_armor[0].inventory_slot == slot
    driver, typed = KeyboardQuestInput.__new__(KeyboardQuestInput), []
    driver._tap = lambda *a, **k: typed.append(a)
    for command in (f'/wbtequip 0 2 5207 {slot}', f'/wbtequipconfirm 1 5207 {slot}'):
        typed.clear()
        driver.chat(command)
        assert typed, command


@pytest.mark.parametrize('slot', [0, 4, 17, 19])
def test_the_other_slots_are_still_refused(slot):
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    driver._tap = lambda *a, **k: None
    with pytest.raises(Exception):
        driver.chat(f'/wbtequip 0 2 5207 {slot}')


HEAD = (b'P\tAarr\t0x000000000000025F\t18\t362\t362\t0\t0\t0.5\t0.6\t2\t12\tSilverpine\t\t\n'
        b'S\t966\t966\t8\t16\t100\t0\t81\tMAGE\tScourge\n')


def test_a_ring_that_scores_below_nothing_is_read_and_replaced():
    """Live 20261225-001736: Ring of Scorn (-3 Spirit, +4 Stamina) scores -3, and ended the run at the start."""
    state = parse_payload(HEAD + b'U\t0\t2\t5207\t11\t20\t15\t0\t1\tPlain Band\t\n'
                          b'W\t11\t3235\t20\t-3\tRing of Scorn\tSPI-3,STA4\nZ\t1\nWG\t1\t0\n', 1)
    assert state.gear_scan_complete and state.equipped_armor[0].score == -3
    assert best_cloth_upgrade(state).name == 'Plain Band'
    bad = ring(1, 3235, -3)
    assert best_cloth_upgrade(snap(gear_scan_complete=True, bag_armor=(bad,), equipped_armor=())) is None


def test_an_unreadable_item_defers_the_gear_and_does_not_end_the_run():
    state = parse_payload(HEAD + b'W\t11\t3235\t20\t5\tOdd Ring\tXYZ9\nZ\t1\n', 1)
    assert not state.gear_scan_complete and 'Odd Ring' in state.gear_problem


def test_a_weapon_he_cannot_use_is_sold():
    """The operator 20261230: 'Why didn't he sell the Simple Dagger?' One item level above his staff, it was kept
    as an upgrade, and he has not learned daggers."""
    def sold(usable, safe=True):
        dagger = BagArmor(0, 1, 4565, 16, 6, 1, 0, usable, 'Simple Dagger')
        state = snap(gear_scan_complete=True, weapon_swap_safe=safe, bag_armor=(dagger,),
                     equipped_armor=(EquippedArmor(16, 6206, 5, 0),))
        state = replace(state, merchant_items=(MerchantItem(0, 1, 4565, 1, 1, 38, 0, False, 'INVTYPE_WEAPON'),),
                        merchant_scan_complete=True, inventory_sale_scan=True)
        return [i.item_id for i in safe_sale_candidates(state, protected_item_ids=frozenset(), require_open=False,
                                                        protect_upgrades=True)]
    assert sold(usable=False) == [4565]
    assert sold(usable=True) == [] and sold(usable=False, safe=False) == []
