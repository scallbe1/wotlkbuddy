from types import SimpleNamespace as NS

import xml.etree.ElementTree as ET

from wotlkbuddy.questing.quest_items import journal_item_needs, spare, remember_catalog

ROBE = ET.fromstring('<Quest id="1961"><Objectives>'
                     '<Objective type="collect_item" entry="2589" count="10" name="Linen Cloth"/>'
                     '<Objective type="collect_item" entry="7293" count="6" name="Dalaran Mana Gem"/>'
                     '</Objectives></Quest>')


def test_the_robe_quest_reserves_its_linen_and_mana_gems():
    catalog = NS(records={1961: ROBE})
    state = NS(quests=(NS(quest_id=1961),))
    assert journal_item_needs(state, catalog) == {2589: 10, 7293: 6}
    assert journal_item_needs(NS(quests=()), catalog) == {}


def test_only_linen_beyond_the_quest_is_spare():
    remember_catalog(NS(records={1961: ROBE}))
    try:
        state = NS(quests=(NS(quest_id=1961),))
        assert spare(2589, 12, state) == 2
        assert spare(2589, 8, state) == 0
        assert spare(2592, 5, state) == 5
    finally:
        remember_catalog(None)


def test_linen_is_kept_when_nothing_has_loaded_the_catalog_yet(monkeypatch):
    # Live 20261221-030203: run-start crafting came before the catalog was
    # loaded, and Gathering Materials' Linen Cloth became bandages.
    from wotlkbuddy.questing import quest_items
    remember_catalog(None)
    try:
        state = NS(quests=(NS(quest_id=1961),))
        assert spare(2589, 12, state) == 2          # loads the checkout's own catalog
        remember_catalog(None)
        monkeypatch.setattr(quest_items, 'CHECKOUT_CATALOG', quest_items.Path('/nonexistent.xml'))
        assert spare(2589, 12, state) == 0          # unreadable: nothing is spare
        assert spare(2589, 12, NS(quests=())) == 12  # empty journal: all of it
    finally:
        remember_catalog(None)
