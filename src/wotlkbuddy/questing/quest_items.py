"""Items the active journal quests still need handed in: never sold or crafted away.

Quest 1961 (the Mage robe after Investigate the Alchemist Shop) asks for ten
Linen Cloth, which First Aid would otherwise turn into bandages and the
vendor sale would sell as spare cloth. The quest belongs to the Mage class
profile, not the zone profile the merchant protection read, so the realm
catalog's collect objectives for every quest in the journal are reserved.
"""
from __future__ import annotations

from pathlib import Path

_CATALOG = [None]


def remember_catalog(catalog):
    """Called by metadata_for with the realm catalog it loaded."""
    _CATALOG[0] = catalog


CHECKOUT_CATALOG = Path(__file__).resolve().parents[3] / 'datadb' / 'QuestCatalog.realm.xml'


def known_catalog():
    """The realm catalog, loading the checkout's own copy if nothing loaded one yet.

    Live 20261221-030203: the run-start bandage crafting came before anything
    had loaded the catalog, so Gathering Materials' ten Linen Cloth looked
    spare and became Heavy Linen Bandages.
    """
    if _CATALOG[0] is None and CHECKOUT_CATALOG.is_file():
        try:
            from wotlkbuddy.questing.realm_quest_catalog import load_realm_catalog
            _CATALOG[0] = load_realm_catalog(CHECKOUT_CATALOG)
        except (OSError, ValueError):
            pass
    return _CATALOG[0]


def journal_item_needs(state, catalog=None):
    """{item entry: count} the quests in the journal ask for (realm catalog)."""
    from wotlkbuddy.questing.capture_quests import objective_rows
    catalog = catalog or known_catalog()
    records = getattr(catalog, 'records', None)
    needs = {}
    if not records:
        return needs
    for quest in getattr(state, 'quests', ()):
        node = records.get(quest.quest_id)
        if node is None:
            continue
        for item, count, _ in objective_rows(node):
            if item > 0:
                needs[item] = needs.get(item, 0) + max(1, count)
    return needs


def spare(item_id, held, state):
    """How many of `item_id` beyond what the journal quests need; none while
    the journal's needs cannot be read."""
    if getattr(state, 'quests', ()) and not getattr(known_catalog(), 'records', None):
        return 0
    return max(0, held - journal_item_needs(state).get(item_id, 0))
