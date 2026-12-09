"""The bot chooses profiles, taxi teams and conditions from the live race."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.cli import main
from wotlkbuddy.live.faction_catalog import character_team, faction_of
from wotlkbuddy.questing.profile import (ProfileError, condition_value,
                                         faction_directory, load_vendor_catalog,
                                         select_profile_from_loader)
from wotlkbuddy.questing.quest_metadata import character_tokens


@pytest.mark.parametrize('race,team', [
    ('Scourge', 'horde'), ('Undead', 'horde'), ('BloodElf', 'horde'), ('Blood Elf', 'horde'),
    ('Tauren', 'horde'), ('Human', 'alliance'), ('NightElf', 'alliance'),
    ('Draenei', 'alliance'), ('gnome', 'alliance'), ('', None), ('Pandaren', None), (None, None)])
def test_faction_from_race(race, team):
    assert faction_of(race) == team


def test_character_team_reads_live_race_and_never_guesses():
    assert character_team(NS(resources=NS(race_token='Dwarf'))) == 'alliance'
    assert character_team(NS(resources=None)) is None
    assert character_team(NS()) is None


def test_faction_directory_refuses_unknown_race():
    assert faction_directory('Human') == 'Alliance'
    assert faction_directory('Troll') == 'Horde'
    with pytest.raises(ProfileError, match='Unknown race'):
        faction_directory('')


@pytest.mark.parametrize('race,horde', [('Undead', True), ('Gnome', False)])
def test_faction_conditions_follow_race(race, horde):
    assert condition_value('Me.IsHorde', level=5, race=race) is horde
    assert condition_value('Me.IsAlliance', level=5, race=race) is (not horde)


def test_faction_conditions_unknown_without_race():
    assert condition_value('Me.IsHorde', level=5, race='') is None
    assert condition_value('Me.IsAlliance || Me.Level > 1', level=5, race='') is True


def test_character_tokens_never_invent_a_race_or_class():
    state = NS(resources=NS(race_token='NightElf', class_token='DRUID'))
    assert character_tokens(state) == ('NightElf', 'Druid')
    assert character_tokens(NS(resources=None)) == ('', '')


def test_missing_race_or_class_makes_conditions_unknown():
    assert condition_value('Me.Race == WoWRace.Human', level=5, race='') is None
    assert condition_value('Me.Class == WoWClass.Mage', level=5, race='Human',
                           class_name='') is None


def test_bundled_auto_loader_only_claims_characters_it_names(tmp_path):
    from wotlkbuddy.questing.profile import native_profiles_root
    native = native_profiles_root()
    tirisfal = select_profile_from_loader(native, level=5, race='Undead', required=False)
    assert tirisfal == native / 'Horde' / 'Starter' / 'Tirisfal-Glades-1-12.xml'
    for race, cls, level in (('Human', 'Mage', 5), ('Orc', 'Mage', 5),
                             ('Undead', 'Priest', 5), ('Undead', 'Mage', 13)):
        assert select_profile_from_loader(native, level=level, race=race,
                                          class_name=cls, required=False) is None


LOADER = '''<HBProfile><QuestOrder>
  <If Condition="Me.IsAlliance">
    <If Condition="Me.Race == WoWRace.Human">
      <CustomBehavior File="LoadProfile" ProfileName="Profile v3\\Alliance\\Northshire" />
    </If>
    <If Condition="Me.Race == WoWRace.Gnome">
      <CustomBehavior File="LoadProfile" ProfileName="Profile v3\\Horde\\Smuggled" />
    </If>
  </If>
  <If Condition="Me.IsHorde">
    <CustomBehavior File="LoadProfile" ProfileName="Profile v3\\Horde\\Deathknell" />
  </If>
</QuestOrder></HBProfile>'''


def profile_xml(path, vendors=''):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('<HBProfile><Vendors>' + vendors + '</Vendors><QuestOrder>'
                    '<PickUp QuestId="123" GiverId="456" GiverName="Giver" '
                    'QuestName="First"/></QuestOrder></HBProfile>', encoding='utf-8')


def test_loader_selects_each_faction_and_never_crosses_trees(tmp_path):
    (tmp_path / 'Auto-Loader.xml').write_text(LOADER)
    for faction, stem in (('Alliance', 'Northshire'), ('Horde', 'Deathknell'),
                          ('Horde', 'Smuggled')):
        profile_xml(tmp_path / 'Profile v3' / faction / f'{stem}.xml')
    assert select_profile_from_loader(tmp_path, level=3, race='Human').stem == 'Northshire'
    assert select_profile_from_loader(tmp_path, level=3, race='Undead').stem == 'Deathknell'
    with pytest.raises(ProfileError, match='escaped Alliance directory'):
        select_profile_from_loader(tmp_path, level=3, race='Gnome')


def test_vendor_catalog_follows_selected_alliance_tree(tmp_path):
    selected = tmp_path / 'Profile v3' / 'Alliance' / 'Elwynn.xml'
    profile_xml(selected, '<Vendor Name="Brother Danil" Entry="152" Type="Food" '
                          'X="-8901" Y="-112" Z="81" />')
    profile_xml(tmp_path / 'Profile v3' / 'Horde' / 'Brill.xml',
                '<Vendor Name="Wrong Faction" Entry="999" Type="Food" X="1" Y="2" Z="3" />')
    vendors = load_vendor_catalog(tmp_path, selected_profile_path=selected)
    assert {v.entry for v in vendors} == {152}


def test_vendor_catalog_without_selection_refuses_two_faction_trees(tmp_path):
    profile_xml(tmp_path / 'Alliance' / 'a.xml')
    profile_xml(tmp_path / 'Horde' / 'h.xml')
    with pytest.raises(ProfileError, match='Both Horde and Alliance'):
        load_vendor_catalog(tmp_path)


def test_run_is_the_progress_command_and_old_name_is_gone(capsys):
    with pytest.raises(SystemExit) as ok:
        main(['run', '--help'])
    assert ok.value.code == 0
    with pytest.raises(SystemExit) as old:
        main(['horde-progress', '--help'])
    assert old.value.code == 2
