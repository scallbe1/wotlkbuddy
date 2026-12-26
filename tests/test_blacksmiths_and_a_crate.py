"""Battle of Hillsbrad, part two: kill five at the smithy, then take the crate that lies among them."""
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
    assert not supported_sequence((crate, crate)) and not supported_sequence((kill, drop, crate))


def test_elixir_of_agony_waits_for_26():
    assert quest_levels()[509] == 26
