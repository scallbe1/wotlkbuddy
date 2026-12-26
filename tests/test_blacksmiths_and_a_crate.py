"""Battle of Hillsbrad, parts two and three: kills first, then the objects that lie among them."""
from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import realm_profile, session_objectives
from wotlkbuddy.questing.group_quests import quest_levels
from wotlkbuddy.questing.profile import QuestingProfile
from wotlkbuddy.questing.realm_execution import supported_sequence
from wotlkbuddy.questing.realm_quest_catalog import RealmQuestCatalog

QUEST = ('<Quest id="529" title="Battle of Hillsbrad" minLevel="19" level="26" maxLevel="0" raceMask="0" '
         'classMask="0" questType="2" disabled="false"><LogDescription>Kill them.</LogDescription>'
         '<Requirements PrevQuestID="0" ExclusiveGroup="0" NextQuestID="0"/>'
         '<Receiver kind="creature" entry="2215" name="High Executor Darthalia"/><Objectives>'
         '<Objective type="creature_credit" entry="2404" count="1" name="Blacksmith Verringtan" text=""/>'
         '<Objective type="creature_credit" entry="2265" count="4" name="Hillsbrad Apprentice Blacksmith" text=""/>'
         '<Objective type="collect_item" entry="3564" count="1" name="Shipment of Iron">'
         '<QuestItemAssociation kind="gameobject" entry="1736" name="Shipment of Iron"/></Objective>'
         '</Objectives></Quest>')
SPAWNS = {2404: Vec3(-548., 39., 49.), 2265: Vec3(-563., 23., 48.), 2215: Vec3(-31., -928., 54.)}
CRATE = Vec3(-569.5, 42.3, 49.9)


@pytest.mark.parametrize('smith, apprentices, crate, where, next_one', [
    (0, 0, 0, Vec3(-31., -928., 54.), ('kill', 2404)),
    (0, 0, 0, CRATE, ('kill', 2404)),       # beside the crate too: first those who stand around it
    (1, 2, 0, CRATE, ('kill', 2265)),
    (1, 4, 0, Vec3(-548., 39., 49.), ('gameobject', 1736)),
    (0, 4, 1, CRATE, ('kill', 2404)),       # took it on the way: the rest is still to be done
])
def test_every_stage_has_a_next_one(monkeypatch, smith, apprentices, crate, where, next_one):
    monkeypatch.setattr(realm_profile, 'metadata_for', lambda db: RealmQuestCatalog({529: ET.fromstring(QUEST)}, 'test'))
    monkeypatch.setattr('wotlkbuddy.questing.realm_execution.object_search_points', lambda *a, **k: (CRATE,))
    row = lambda i, kind, name, n, of: NS(index=i, kind=kind, description=f'{name}: {n}/{of}', done=n == of)
    state = NS(truncated=False, resources=NS(race_token='Scourge', class_token='MAGE'), quest_completions=(),
               tracked_item_id=None, tracked_item_name=None,
               player=NS(guid='me', level=25, dead=False, in_combat=False), quests=(NS(
                   quest_id=529, title='Battle of Hillsbrad', level=26, complete=False, objectives=(
                       row(1, 'monster', 'Blacksmith Verringtan slain', smith, 1),
                       row(2, 'monster', 'Hillsbrad Apprentice Blacksmith slain', apprentices, 4),
                       row(3, 'item', 'Shipment of Iron', crate, 1))),))
    here = NS(map_id=0, position=where)
    db = NS(find=lambda entry, map_id, limit: (NS(position=SPAWNS[entry]),))
    profile = realm_profile.augment_profile(QuestingProfile('zone', 'x.xml', (), (), (), .2, 2, ()), state, here, db)
    mode, target, _, _ = session_objectives.select_objective(NS(only='all'), profile, state, here)
    assert (mode, target.mob_entry if mode == 'kill' else target.object_id) == next_one


def test_which_mixes_are_understood():
    kill = NS(kind='KillMob', sources=())
    crate = NS(kind='CollectItem', sources=(NS(kind='gameobject'),))
    drop = NS(kind='CollectItem', sources=(NS(kind='mob'),))
    assert supported_sequence((kill, kill, crate)) and supported_sequence((crate,)) and supported_sequence((kill, drop))
    notice = NS(kind='UseObject', sources=())
    assert supported_sequence((kill, kill, notice, crate))
    assert not supported_sequence((crate, kill)) and not supported_sequence((kill, drop, crate))


def test_elixir_of_agony_waits_for_26():
    assert quest_levels()[509] == 26


PART_THREE = ('<Quest id="532" title="Battle of Hillsbrad" minLevel="19" level="26" maxLevel="0" raceMask="0" '
              'classMask="0" questType="2" disabled="false"><LogDescription>Kill Magistrate Burnside and 5 Hillsbrad '
              'Councilmen.  Destroy the Hillsbrad Proclamation.  Steal the Hillsbrad Town Registry.</LogDescription>'
              '<Requirements PrevQuestID="0" ExclusiveGroup="0" NextQuestID="0" SpecialFlags="32" StartItem="0"/>'
              '<Receiver kind="creature" entry="2215" name="High Executor Darthalia"/><Objectives>'
              '<Objective type="creature_credit" entry="2335" count="1" name="Magistrate Burnside" text=""/>'
              '<Objective type="creature_credit" entry="2387" count="5" name="Hillsbrad Councilman" text=""/>'
              '<Objective type="gameobject_credit" entry="1761" count="1" name="Hillsbrad Proclamation" '
              'text="Hillsbrad Proclamation destroyed"/>'
              '<Objective type="collect_item" entry="3657" count="1" name="Hillsbrad Town Registry">'
              '<QuestItemAssociation kind="gameobject" entry="1759" name="Hillsbrad Town Registry"/></Objective>'
              '</Objectives></Quest>')


@pytest.mark.parametrize('level, done, next_one', [
    (25, (0, 0, 0, 0), ('kill', 2387)),             # Burnside is 30: the councilmen first
    (25, (0, 5, 0, 0), None),                       # nor to the papers at his feet
    (28, (0, 5, 0, 0), ('kill', 2335)),
    (28, (1, 5, 0, 0), ('gameobject', 1761)),
    (28, (1, 5, 1, 0), ('gameobject', 1759)),
])
def test_part_three_leaves_the_magistrate_until_he_can_take_him(monkeypatch, level, done, next_one):
    node, hall = ET.fromstring(PART_THREE), Vec3(-488., 117., 60.)
    monkeypatch.setattr(realm_profile, 'metadata_for', lambda db: RealmQuestCatalog({532: node}, 'test'))
    monkeypatch.setattr('wotlkbuddy.questing.realm_execution.object_search_points', lambda *a, **k: (hall,))
    names = (('monster', 'Magistrate Burnside slain', 1), ('monster', 'Hillsbrad Councilman slain', 5),
             ('object', 'Hillsbrad Proclamation destroyed', 1), ('item', 'Hillsbrad Town Registry', 1))
    rows = tuple(NS(index=i, kind=k, description=f'{n}: {d}/{of}', done=d == of)
                 for i, ((k, n, of), d) in enumerate(zip(names, done), 1))
    state = NS(truncated=False, resources=NS(race_token='Scourge', class_token='MAGE'), quest_completions=(),
               tracked_item_id=None, tracked_item_name=None,
               player=NS(guid='me', level=level, dead=False, in_combat=False),
               quests=(NS(quest_id=532, title='Battle of Hillsbrad', level=26, complete=False, objectives=rows),))
    here = NS(map_id=0, position=Vec3(-31., -928., 54.))
    db = NS(find=lambda entry, map_id, limit: (NS(position=SPAWNS.get(entry, hall)),))
    profile = realm_profile.augment_profile(QuestingProfile('zone', 'x.xml', (), (), (), .2, 2, ()), state, here, db)
    mode, target, _, _ = session_objectives.select_objective(NS(only='all'), profile, state, here)
    assert (target and (mode, target.mob_entry if mode == 'kill' else target.object_id)) == next_one
    from wotlkbuddy.questing.objective_diagnostics import active_journal_coverage
    assert active_journal_coverage(profile, state)[0]['status'] == (
        'pending' if next_one else 'its_strongest_target_waits_for_level_28')


def test_destroy_is_a_click_only_when_he_gets_nothing_to_do_it_with(monkeypatch):
    from wotlkbuddy.questing.realm_execution import compile_objectives
    monkeypatch.setattr('wotlkbuddy.questing.realm_execution.object_search_points', lambda *a, **k: (CRATE,))
    db, here = NS(find=lambda *a: (NS(position=CRATE),)), NS(map_id=0, position=CRATE)
    description = lambda item: ET.fromstring(PART_THREE.replace('5 Hillsbrad Councilmen', '5 Hillsbrad Councilman')
                                             .replace('StartItem="0"', f'StartItem="{item}"'))
    assert [o.kind for o in compile_objectives(description(0), None, db, here)] == [
        'KillMob', 'KillMob', 'UseObject', 'CollectItem']
    assert compile_objectives(description(1234), None, db, here) is None
