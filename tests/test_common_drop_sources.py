from wotlkbuddy.questing.quest_loot import creature_sources_for_item

DALARAN = (1867, 1889, 1914, 1915)


def test_linen_cloth_has_its_full_list_of_creature_sources():
    linen = creature_sources_for_item(2589)
    assert len(linen) > 500
    assert set(DALARAN) <= set(linen)


def test_the_dalaran_mana_gem_comes_from_the_dalaran_mages():
    assert set(DALARAN) <= set(creature_sources_for_item(7293))
