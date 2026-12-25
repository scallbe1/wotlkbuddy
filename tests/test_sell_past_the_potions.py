"""Potions he keeps must not hide what is for sale behind them (live 20261225-043841)."""
import pytest

from test_vendor_recovery_v029 import ENTRY, NPC, MerchantGame, profile
from wotlkbuddy.live.codec import MerchantItem
from wotlkbuddy.questing.bag_pressure import BagSpaceBlocked
from wotlkbuddy.questing.merchant import sell_at_verified_merchant

MINOR = 118


class FullBags(MerchantGame):
    """The frame only has room for four rows, in bag order, kept items last."""

    def __init__(self, junk):
        super().__init__()
        self.last = set()
        self.kept_commands = []
        potions = [MerchantItem(0, n, MINOR, 20, 0, 5, 0, False, '') for n in range(1, 6)]
        cloaks = [MerchantItem(1, n, 3363+n, 1, 1, 7, 0, False, 'INVTYPE_CLOAK') for n in range(1, junk+1)]
        self.items = {(i.bag, i.slot): i for i in potions+cloaks}

    def chat(self, command):
        if command.startswith('/wbtkeep '):
            self.kept_commands.append(command)
            self.last |= set(map(int, command[9:].split(',')))
        super().chat(command)

    def capture(self):
        whole = self.items
        rows = sorted(whole.items(), key=lambda kv: (kv[1].item_id in self.last, kv[0]))
        self.items = dict(rows[:4])
        try:
            return super().capture()
        finally:
            self.items = whole


def sell(game, logs):
    return sell_at_verified_merchant(npc_name=NPC, npc_id=ENTRY, profile=profile(), capture=game.capture,
                                     driver=game.driver, sleep=game.clock.sleep, now=game.clock.now, log=logs.append)


def test_the_cloaks_behind_five_stacks_of_potions_are_sold():
    game, logs = FullBags(junk=6), []
    report = sell(game, logs)
    assert len(report.items_sold) == 6 and {row[2] for row in report.items_sold}.isdisjoint({MINOR})
    assert sum(i.item_id == MINOR for i in game.items.values()) == 5
    assert game.kept_commands == ['/wbtkeep 118']
    assert any('items kept: [118]' in line for line in logs)


def test_with_nothing_but_potions_it_asks_once_and_says_so():
    game, logs = FullBags(junk=0), []
    with pytest.raises(BagSpaceBlocked):
        sell(game, logs)
    assert game.kept_commands == ['/wbtkeep 118']


def test_the_command_is_allowed():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    keys = NS(_tap=lambda *a, **k: None)
    KeyboardQuestInput.chat(keys, '/wbtkeep 118,2455,858')
    for bad in ('/wbtkeep', '/wbtkeep 0', '/wbtkeep 1;2', '/wbtkeep '+','.join(['118']*21)):
        with pytest.raises(ValueError):
            KeyboardQuestInput.chat(keys, bad)
