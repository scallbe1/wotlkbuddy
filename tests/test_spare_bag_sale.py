"""The operator: as bags get upgraded, sell the smaller ones; once all four worn bags are
a size, sell extra bags of that size. And sell gemstones."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.merchant import safe_sale_candidates
from wotlkbuddy.live.codec import MerchantItem


def row(item_id, *, bag, slot, quality=1, equip_loc='INVTYPE_BAG', price=40, quest=0):
    return MerchantItem(bag=bag, slot=slot, item_id=item_id, quantity=1, quality=quality,
                        vendor_price=price, quest_flag=quest, locked=False, equip_loc=equip_loc)


def shop(*items, worn=(6, 6, 6, 6), carried=()):
    return NS(truncated=False, merchant_open=True, merchant_scan_complete=True,
              resources=NS(money_copper=5000, free_bag_slots=1), item_quest_starters=(),
              inventory_sale_scan=False, equipped_armor=(), bag_armor=(),
              gear_scan_complete=False, mage_supplies=None, merchant_items=tuple(items),
              bag_slots=tuple((i + 1, 900 + i if size else 0, size, 0) for i, size in enumerate(worn)),
              bag_candidates=tuple(carried))


def sold_ids(*items, **kw):
    return {item.item_id for item in safe_sale_candidates(
        shop(*items, **kw), protected_item_ids=frozenset())}


def test_a_smaller_or_same_size_spare_is_sold():
    pouch = row(828, bag=2, slot=6)                        # Small Blue Pouch, 6 slots
    assert sold_ids(pouch, carried=((2, 6, 828, 6),)) == {828}
    assert sold_ids(pouch, worn=(8, 8, 8, 8), carried=((2, 6, 828, 6),)) == {828}


def test_a_bigger_bag_or_an_empty_bag_slot_keeps_it():
    big = row(4245, bag=2, slot=6, quality=2)              # 10 slots: an upgrade
    assert sold_ids(big, carried=((2, 6, 4245, 10),)) == set()
    pouch = row(828, bag=2, slot=6)
    assert sold_ids(pouch, worn=(6, 6, 6, 0), carried=((2, 6, 828, 6),)) == set()


def test_a_bag_of_unknown_size_or_from_a_quest_stays():
    assert sold_ids(row(828, bag=2, slot=6)) == set()
    assert sold_ids(row(828, bag=2, slot=6, quest=1), carried=((2, 6, 828, 6),)) == set()


def test_gemstones_are_sold():
    malachite = row(774, bag=1, slot=3, quality=2, equip_loc='VENDOR_GEM', price=15)
    assert sold_ids(malachite) == {774}


def test_pouches_are_sold_at_the_merchant_from_the_bags_seen_before_it_opened():
    # Live 20261220-213718: the addon leaves its bag snapshot out while a
    # merchant window is open, so two Small Blue Pouches and a Small Brown
    # Pouch were kept as 'retained candidate rows'.
    from wotlkbuddy.live import bag_memory
    walking = NS(player=NS(guid='arlan'), bag_slots=((1, 804, 6, 0), (2, 828, 6, 0),
                                                     (3, 4496, 6, 0), (4, 828, 6, 0)),
                 bag_candidates=((0, 7, 828, 6), (0, 9, 4496, 6)))
    bag_memory.remember_bags(walking)
    at_merchant = shop(row(828, bag=0, slot=7), row(4496, bag=0, slot=9), row(828, bag=0, slot=12))
    at_merchant.player = NS(guid='arlan')
    at_merchant.bag_slots, at_merchant.bag_candidates = (), ()
    sold = safe_sale_candidates(at_merchant, protected_item_ids=frozenset())
    assert sorted((i.item_id, i.slot) for i in sold) == [(828, 7), (828, 12), (4496, 9)]
    # Nothing remembered for another character: nothing sold.
    stranger = shop(row(828, bag=0, slot=7))
    stranger.player = NS(guid='someone')
    stranger.bag_slots, stranger.bag_candidates = (), ()
    assert safe_sale_candidates(stranger, protected_item_ids=frozenset()) == ()
