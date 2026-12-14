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
