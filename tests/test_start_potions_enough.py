from types import SimpleNamespace as NS

from wotlkbuddy.questing import session_inventory as si
from wotlkbuddy.questing.potion_procurement import HEALTH_RANKS


def state(potions):
    stack = NS(item=HEALTH_RANKS[0], quantity=potions, level=1)
    return NS(truncated=False, player=NS(level=12),
              potion_inventory=NS(bag_complete=True, stacks=(stack,), uses_mana=False))


def test_three_healing_potions_are_enough_to_start_without_town():
    assert si.enough_potions_to_start(state(3))
    assert not si.enough_potions_to_start(state(2))


def test_run_start_with_potions_sells_and_buys_only_close_by(monkeypatch):
    calls = {}
    full = state(4)
    full.player.dead = full.player.in_combat = False
    full.resources = NS(money_copper=7000)
    full.trainer_open = full.merchant_open = full.loot_open = False
    full.dialog = None
    monkeypatch.setattr(si, 'free_bag_space', lambda **k: calls.setdefault('sale', k['local_only']))
    monkeypatch.setattr('wotlkbuddy.questing.merchant.estimated_vendor_copper', lambda *a: 100)
    inv = si.SessionInventory.__new__(si.SessionInventory)
    inv.replenish_potions = lambda **k: calls.setdefault('start', k['start'])
    inv.record_sale = lambda sale: sale
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    inv.liquidate_in_town(profile=None, profiles_root=None, pid=1, cap=lambda: full,
                          driver=driver, nav=None, db=None, log=lambda _: None, start=True)
    assert calls == {'sale': True, 'start': False}
