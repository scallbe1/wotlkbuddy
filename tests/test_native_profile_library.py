"""Native profiles are authoritative for migrated routes, not external overrides."""
from xml.etree import ElementTree as ET

import pytest

from wotlkbuddy.questing import profile
from wotlkbuddy.questing.profile import (
    ProfileError, load_questing_profile, load_vendor_catalog,
    native_profiles_root, select_quest_profile,
    choose_quest_profile,
)


@pytest.mark.parametrize('level', [1, 11, 12])
def test_native_tirisfal_without_import_directory(tmp_path, level):
    chosen = select_quest_profile(tmp_path / 'missing', level=level, race='Undead')
    assert chosen == native_profiles_root() / 'Horde/Starter/Tirisfal-Glades-1-12.xml'
    parsed = load_questing_profile(chosen)
    assert parsed.name.startswith('WotLKBuddy: Tirisfal Glades')
    assert {358, 375, 371, 369}.issubset({q.quest_id for q in parsed.quests})
    assert {o.kind for q in parsed.quests if q.quest_id == 358
            for o in q.objectives} == {'KillMob', 'CollectItem'}
    assert 1273 not in {v.entry for v in parsed.vendors}
    tree = ET.parse(chosen)
    assert not tree.findall(".//AbandonQuest[@QuestId='375']")
    assert len(tree.findall(".//TurnIn[@QuestId='375']")) == 1


@pytest.mark.parametrize('level,race,cls', [(13,'Undead','Mage'),
                                            (11,'Orc','Mage'),
                                            (11,'Undead','Priest')])
def test_unmigrated_route_uses_original_loader(monkeypatch, tmp_path, level, race, cls):
    expected = tmp_path / 'Horde' / 'imported.xml'
    native_loader = profile.select_profile_from_loader
    def imported(root, *, level, race, class_name, required=True):
        if root == native_profiles_root():
            # The bundled Auto-Loader has no profile for these characters.
            assert native_loader(root, level=level, race=race, class_name=class_name,
                                 required=required) is None
            return None
        assert root == tmp_path
        return expected
    monkeypatch.setattr(profile, 'select_profile_from_loader', imported)
    assert select_quest_profile(tmp_path, level=level, race=race,
                                class_name=cls) == expected


def test_level_band_switch_keeps_profile_holding_active_journal_quests(monkeypatch, tmp_path):
    barrens = tmp_path / 'Horde' / 'barrens.xml'
    barrens.parent.mkdir(parents=True)
    barrens.write_text('<HBProfile><Quests><Quest Id="787" Name="X"/></Quests></HBProfile>',
                       encoding='utf-8')
    monkeypatch.setattr(profile, 'select_profile_from_loader',
                        lambda root, *, level, race, class_name, required=True: barrens)
    # Run 20261129-081239: level 13 with quest 398 still in the journal must
    # stay on Tirisfal instead of idling on the Barrens band.
    assert choose_quest_profile(tmp_path, level=13, race='Undead', journal_quest_ids=(398,)) == \
        native_profiles_root() / 'Horde/Starter/Tirisfal-Glades-1-12.xml'
    assert choose_quest_profile(tmp_path, level=13, race='Undead') == barrens
    assert choose_quest_profile(tmp_path, level=13, race='Undead', journal_quest_ids=(787,)) == barrens


def test_missing_native_data_fails_explicitly(monkeypatch, tmp_path):
    monkeypatch.setattr(profile, 'native_profiles_root', lambda: tmp_path)
    with pytest.raises(ProfileError, match='Missing Auto-Loader.xml'):
        select_quest_profile(tmp_path, level=11, race='Undead')


def test_native_catalog_works_without_external_profiles(tmp_path):
    chosen = select_quest_profile(tmp_path, level=11, race='Undead')
    vendors = load_vendor_catalog(tmp_path, selected_profile_path=chosen)
    assert 2128 in {v.entry for v in vendors}


def test_native_catalog_retains_nested_imported_vendors(tmp_path):
    imported = tmp_path / 'Profile v3' / 'Horde'
    imported.mkdir(parents=True)
    (imported / 'test.xml').write_text(
        '<HBProfile><Vendors><Vendor Name="Example" Entry="999999" Type="Food" '
        'X="1" Y="2" Z="3"/></Vendors></HBProfile>', encoding='utf-8')
    chosen = select_quest_profile(tmp_path, level=11, race='Undead')
    vendors = load_vendor_catalog(tmp_path, selected_profile_path=chosen)
    assert {2128,999999}.issubset({v.entry for v in vendors})
