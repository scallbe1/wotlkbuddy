"""The bundled Mage class quests profile: Gathering Materials farms the low-level Dalaran camps."""
from pathlib import Path

from wotlkbuddy.questing.profile import faction_profiles, load_questing_profile, native_profiles_root

BUNDLED = native_profiles_root() / 'Horde' / 'Class' / 'Mage-Class-Quests.xml'


def test_gathering_materials_farms_the_lower_level_camps():
    profile = load_questing_profile(BUNDLED)
    gems = next(q for q in profile.quests if q.quest_id == 1961).objectives[0]
    assert {s.entry for s in gems.sources} == {1867, 1912, 1914}   # no Watchers, Wizards, Warders
    assert all(h.y > 900 for h in gems.hotspots)                    # north of the Wizards' camp (y < 800)


def test_the_bundled_copy_is_read_before_the_external_tree(tmp_path):
    external = tmp_path / 'Profile v3' / 'Horde' / 'Class Quests_Mage Class Quests.xml'
    external.parent.mkdir(parents=True)
    external.write_text('<HBProfile/>')
    paths = faction_profiles('Horde', tmp_path)
    assert paths.index(BUNDLED) < paths.index(external.resolve())
