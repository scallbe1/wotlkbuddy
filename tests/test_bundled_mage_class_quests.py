"""The imported Questing-profiles tree is the default root; Gathering Materials farms the low-level camps."""
from wotlkbuddy.questing.profile import (bundled_questing_profiles, faction_profiles,
                                         load_questing_profile, select_quest_profile)

MAGE = bundled_questing_profiles() / 'Profile v3' / 'Horde' / 'Class Quests_Mage Class Quests.xml'


def test_the_whole_tree_is_imported():
    root = bundled_questing_profiles()
    assert (root / 'Auto-Loader.xml').is_file()
    assert len(list((root / 'Profile v3' / 'Horde').glob('*.xml'))) >= 100
    assert len(list((root / 'Profile v3' / 'Alliance').glob('*.xml'))) >= 90
    assert MAGE in faction_profiles('Horde', root)


def test_gathering_materials_farms_the_lower_level_camps():
    profile = load_questing_profile(MAGE)
    gems = next(q for q in profile.quests if q.quest_id == 1961).objectives[0]
    assert {s.entry for s in gems.sources} == {1867, 1912, 1914}   # no Watchers, Wizards, Warders
    assert all(h.y > 900 for h in gems.hotspots)                    # north of the Wizards' camp (y < 800)


def test_a_level_18_undead_mage_gets_a_profile_from_the_imported_tree():
    chosen = select_quest_profile(bundled_questing_profiles(), level=18, race='Undead')
    assert chosen.is_file() and bundled_questing_profiles() in chosen.parents


def test_the_hidden_niche_is_handed_in_at_the_dusty_shelf():
    silverpine = load_questing_profile(bundled_questing_profiles() / 'Profile v3' / 'Horde'
                                       / 'Extra Zones_Silverpine Forest.xml')
    step = next(s for s in silverpine.steps if s.kind == 'turnin' and s.quest_id == 461)
    assert step.entry == 112888 and step.npc_name == 'Dusty Shelf'
    assert step.giver_type == "object"
    assert abs(step.world_position.x - 971.939) < .01 and abs(step.world_position.y - 704.891) < .01
