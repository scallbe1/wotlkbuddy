"""The operator 20261219: Andrea Boynton in the Sepulcher sells armor upgrades we should buy."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import BagArmor, EquippedArmor
from wotlkbuddy.questing.gear_procurement import (
    buy_one, load_offers, shopping_list, spend_limit, vendor_plans)

ANDREA = 3554


def andrea():
    offers = tuple(o for o in load_offers() if o.entry == ANDREA)
    assert {o.item_name for o in offers} >= {'Wise Man\'s Belt', 'Heavy Weave Bracers', 'Solstice Robe'}
    return offers


def arlan(level=15, bags=()):
    # Worn scores as the addon reports them: armor plus weighted caster stats.
    worn = (EquippedArmor(6, 1, 12, 9, 'Apprentice Sash'), EquippedArmor(9, 2, 12, 8, 'Calico Bracers'),
            EquippedArmor(5, 3, 5, 6, "Apprentice's Robe"), EquippedArmor(7, 4, 20, 58, 'Silky Pants'))
    return NS(player=NS(level=level), equipped_armor=worn, bag_armor=bags)


def test_the_sepulcher_clothier_sells_him_belt_robe_bracers_and_more():
    picks = shopping_list(andrea(), arlan(), spend_limit(10868))
    names = [p.item_name for p in picks]
    assert names[:2] == ['Solstice Robe', "Wise Man's Belt"]   # gains 64 and 60 first
    assert 'Solstice Robe' in names                       # score 70 beats Whispering Vest's 64 for the chest
    assert 'Whispering Vest' not in names
    assert 'Heavy Weave Pants' not in names               # worn pants have intellect: no downgrade
    richer = [p.item_name for p in shopping_list(andrea(), arlan(), 10**6)]
    assert 'Heavy Weave Bracers' in richer                # plain cloth, 13 armor over 8: an upgrade
    assert sum(p.price for p in picks) <= spend_limit(10868)


def test_level_money_and_bag_items_limit_what_he_buys():
    assert all(p.required_level <= 12 for p in shopping_list(andrea(), arlan(level=12), 10**6))
    assert shopping_list(andrea(), arlan(), spend_limit(2500)) == []   # the reserve is kept
    belt = BagArmor(0, 3, 99, 6, 25, 15, 80, True, 'Better Belt')
    assert "Wise Man's Belt" not in [p.item_name for p in shopping_list(andrea(), arlan(bags=(belt,)), 10**6)]


class Db:
    def nearby(self, map_id, origin, radius, z_band):
        return [NS(entry=ANDREA, position=Vec3(500., 1600., 70.)), NS(entry=1, position=Vec3(510., 1600., 70.))]


def test_only_vendors_in_reach_that_sell_an_upgrade_and_are_not_hostile():
    here = Vec3(480., 1600., 70.)
    plans = vendor_plans(load_offers(), arlan(), Db(), origin=here, map_id=0, radius=120, budget=10**6)
    assert [p[0].entry for p in plans] == [ANDREA] and plans[0][1] == 'Andrea Boynton'
    assert vendor_plans(load_offers(), arlan(), Db(), origin=here, map_id=0, radius=10, budget=10**6) == []
    assert vendor_plans(load_offers(), arlan(), Db(), origin=here, map_id=0, radius=120, budget=10**6,
                        friendly=lambda faction: False) == []


def test_a_purchase_is_confirmed_by_bag_and_copper_and_never_repeated():
    belt = next(o for o in andrea() if o.item_name == "Wise Man's Belt")
    sent, logs = [], []
    state = NS(player=NS(target_guid='0xF130000DE2000ABC'), resources=NS(money_copper=10868), bag_armor=())
    after = NS(player=state.player, resources=NS(money_copper=10868 - belt.price),
               bag_armor=(BagArmor(0, 4, belt.item, 6, 20, 15, 50, True, belt.item_name),))
    _, ok = buy_one(state, belt, driver=NS(chat=sent.append), fresh=lambda s: after, log=logs.append)
    assert ok and sent == [f'/wbtbuygear {belt.item} {belt.price} 0xF130000DE2000ABC 2500']
    sent.clear()
    _, ok = buy_one(state, belt, driver=NS(chat=sent.append), fresh=lambda s: state, log=logs.append)
    assert not ok and len(sent) == 1 and 'not confirmed' in logs[-1]


def test_the_purchase_command_passes_the_live_command_filter():
    # Live 20261219-170129: 'Only verified quest-targeting and fixed quest API
    # commands are allowed' refused every /wbtbuygear at Andrea Boynton.
    import re
    from pathlib import Path
    source = Path('src/wotlkbuddy/questing/interaction.py').read_text()
    pattern = re.search(r"r'(/wbtbuygear [^']+)'", source).group(1)
    assert re.fullmatch(pattern, '/wbtbuygear 4786 1393 0xF130000DE2000ABC 2500')
    assert not re.fullmatch(pattern, '/wbtbuygear 4786 1393 0xF130000DE2000ABC 2500; /run Logout()')


def test_a_reputation_discount_is_a_confirmed_purchase():
    belt = next(o for o in andrea() if o.item_name == "Wise Man's Belt")
    logs = []
    state = NS(player=NS(target_guid='0xF130000DE2000ABC'), resources=NS(money_copper=10868), bag_armor=())
    after = NS(player=state.player, resources=NS(money_copper=10868 - 1323),
               bag_armor=(BagArmor(0, 4, belt.item, 6, 20, 15, 50, True, belt.item_name),))
    _, ok = buy_one(state, belt, driver=NS(chat=lambda c: None), fresh=lambda s: after, log=logs.append)
    assert ok and logs[-1] == "Armor bought: Wise Man's Belt for 1323c"


def test_replaced_armor_is_sold_at_the_same_vendor(monkeypatch):
    """Live 20261219-192412: five replaced pieces were carried off in the bags."""
    from wotlkbuddy.questing import merchant
    from wotlkbuddy.questing.gear_procurement import sell_replaced
    calls, logs = [], []
    report = NS(items_sold=((0, 1, 4, 1),) * 5, copper_received=120, before_free=21, after_free=26)
    monkeypatch.setattr(merchant, 'sell_at_verified_merchant', lambda **kw: calls.append(kw) or report)
    sell_replaced('Andrea Boynton', ANDREA, cap=None, driver=None, profile=object(),
                  log=logs.append, sleep=None, now=None)
    assert calls[0]['npc_id'] == ANDREA and calls[0]['protect_mage_gear'] is True
    assert logs[-1] == 'Sold replaced armor and junk at Andrea Boynton: 5 item(s), 120c, free bag slots 21 -> 26'


def test_nothing_that_wants_a_pvp_rank_is_on_the_list():
    """Live 20261230-035911: Sergeant Ba'sha's Sergeant's Cloak, asked for twice. 'you cant buy armor upgrades that are from PVP'."""
    from wotlkbuddy.questing.gear_procurement import load_offers
    offers = load_offers()
    assert len(offers) > 700 and not {12799, 12792, 12777, 12805} & {o.entry for o in offers}
    assert not any('Sergeant' in o.item_name or 'Champion' in o.item_name for o in offers)
