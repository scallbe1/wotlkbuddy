"""A spare bag carried inside a bag is cargo, not equipment."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.merchant import safe_sale_candidates
from wotlkbuddy.live.codec import MerchantItem


def row(item_id, *, bag, slot, quality=1, equip_loc='INVTYPE_BAG', price=40):
    return MerchantItem(bag=bag, slot=slot, item_id=item_id, quantity=1, quality=quality,
                        vendor_price=price, quest_flag=0, locked=False, equip_loc=equip_loc)


def shop(*items):
    return NS(truncated=False, merchant_open=True, merchant_scan_complete=True,
              resources=NS(money_copper=5000, free_bag_slots=1), item_quest_starters=(),
              inventory_sale_scan=False, equipped_armor=(), bag_armor=(),
              gear_scan_complete=False, mage_supplies=None, merchant_items=tuple(items))


def sold_ids(*items):
    return {item.item_id for item in safe_sale_candidates(
        shop(*items), protected_item_ids=frozenset())}


def test_a_spare_bag_waiting_inside_a_bag_is_sellable():
    # Two Green Leather Bags and two Small Red Pouches fill the bag slots, so a
    # third pouch is only ever filling a slot of its own.
    assert sold_ids(row(5572, bag=1017511, slot=6)) == {5572}


def test_a_worn_bag_stays_on():
    assert sold_ids(row(5573, bag=-1, slot=19), row(805, bag=-1, slot=21)) == set()


def test_a_bag_we_could_still_want_is_not_pushed_on_the_vendor():
    # An uncommon bag is a possible upgrade, and a bag we were given for a
    # quest is not ours to liquidate.
    assert sold_ids(row(5573, bag=1017511, slot=6, quality=2)) == set()
    assert sold_ids(MerchantItem(bag=1017511, slot=6, item_id=5572, quantity=1, quality=1,
                                 vendor_price=40, quest_flag=1, locked=False,
                                 equip_loc='INVTYPE_BAG')) == set()
