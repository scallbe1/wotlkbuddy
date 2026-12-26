"""Live 20261226-180452: 'he isnt clearing out his bags'. Everything the addon sends no longer fitted, the list of
what he wears was left out, and without it no armor is sold in case it is better than his."""
from test_postquest_v021 import snap

from wotlkbuddy.live.codec import MAX_PAYLOAD, EquippedArmor, MerchantItem, decode_pixels, encode_pixels, COLS
from wotlkbuddy.questing import defense
from wotlkbuddy.questing.interaction import KeyboardQuestInput
from wotlkbuddy.questing.merchant import safe_sale_candidates
from types import SimpleNamespace as NS

# What he kept that day: worn bracers, two cloaks and gloves, boots, an axe, a staff, two shields.
KEPT = ((1732, 0, 73, 'INVTYPE_WRIST'), (1766, 0, 131, 'INVTYPE_CLOAK'), (1788, 0, 176, 'INVTYPE_FEET'),
        (1812, 0, 452, 'INVTYPE_2HWEAPON'), (1813, 0, 522, 'INVTYPE_2HWEAPON'), (2217, 0, 243, 'INVTYPE_SHIELD'),
        (2976, 2, 171, 'INVTYPE_HAND'), (14729, 2, 870, 'INVTYPE_SHIELD'))


def test_with_the_list_of_what_he_wears_the_old_armor_is_sold():
    rows = tuple(MerchantItem(1, i, item, 1, quality, price, 0, False, where)
                 for i, (item, quality, price, where) in enumerate(KEPT, 1))
    sold = lambda complete: [i.item_id for i in safe_sale_candidates(
        snap(gear_scan_complete=complete, equipped_armor=(EquippedArmor(15, 1, 28, 52),), merchant_items=rows,
             merchant_scan_complete=True), protected_item_ids=frozenset(), require_open=False, protect_upgrades=True)]
    assert sold(True) == [item for item, *_ in KEPT] and sold(False) == []


def test_a_frame_half_as_long_again_is_read():
    data = b'P' * 6500
    pixels = encode_pixels(data, 7)
    assert MAX_PAYLOAD >= 6800 and decode_pixels(lambda x, y: pixels[y*COLS+x]) == (7, data)


def test_on_another_bar_page_he_turns_back_to_his_spells():
    driver, typed = KeyboardQuestInput.__new__(KeyboardQuestInput), []
    driver._tap = lambda *a, **k: typed.append(a)
    driver.chat('/changeactionbar 1')
    assert typed
    said, sent = [], []
    state = NS(player=NS(health=361, max_health=495), resources=NS(mana=1437, max_mana=1506), action_spells=(),
               actionbar_page=2, current_cast_remaining_ms=0, fireball_cast_remaining_ms=0)
    look = lambda: defense.await_ready_spell(state, driver=NS(chat=sent.append), fresh=lambda s, _: s, log=said.append,
                                             target_guid='x', readiness_waits=0, melee_target=None)
    look()
    assert sent == ['/changeactionbar 1'] and 'bar page 2' in said[0]
    state.actionbar_page = 1
    look()
    assert len(sent) == 1
