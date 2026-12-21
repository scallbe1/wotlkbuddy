"""Gathering Materials (1961): the profile lists the mana gems, the journal also wants linen."""
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.questing.drop_objectives import with_drop_objectives
from wotlkbuddy.questing.profile import ObjectiveSpec, OrderStep, QuestingProfile, QuestSpec, Source

ROOT = Path(__file__).resolve().parents[1]
DALARAN = (Source('mob', 1867, 'Dalaran Apprentice'), Source('mob', 1889, 'Dalaran Wizard'))


def catalog():
    from wotlkbuddy.questing.realm_quest_catalog import load_realm_catalog
    return load_realm_catalog(ROOT/'datadb'/'QuestCatalog.realm.xml')


def profile():
    gems = ObjectiveSpec('CollectItem', 7293, 6, DALARAN, (Vec3(262.59, 680.15, 40.87),))
    steps = (OrderStep('pickup', 1961, 'Gathering Materials', 4568, npc_name='Anastasia Hartwell'),
             OrderStep('objective', 1961, 'Gathering Materials', 7293, 'CollectItem', 6),
             OrderStep('objective', 1961, 'Gathering Materials', 2589, 'CollectItem', 10),
             OrderStep('turnin', 1961, 'Gathering Materials', 4576, npc_name='Josef Gregorian'))
    return QuestingProfile('Mage Class Quests', 'mage.xml', (QuestSpec(1961, 'Gathering Materials', (gems,)),),
                           (), steps, .2, 2, ())


def state():
    quest = QuestRecord(1961, 15, False, 'Gathering Materials', (
        QuestObjective(1, False, 'item', 'Linen Cloth: 0/10'),
        QuestObjective(2, False, 'item', 'Dalaran Mana Gem: 2/6')))
    return NS(quests=(quest,), tracked_item_id=None, tracked_item_name=None)


def test_the_linen_the_profile_leaves_out_is_collected_from_the_mana_gem_mobs():
    logs = []
    out = with_drop_objectives(profile(), state(), catalog(), logs.append)
    spec = out.quests[0]
    assert [(o.entry, o.count) for o in spec.objectives] == [(2589, 10), (7293, 6)]
    linen = spec.objectives[0]
    assert {s.entry for s in linen.sources} == {1867, 1889} and linen.hotspots
    assert len(out.steps) == len(profile().steps)          # the QuestOrder already lists it
    assert any('Linen Cloth x10' in line for line in logs)


def test_the_quest_is_workable_once_filled_in():
    from wotlkbuddy.questing.combat import next_collect_objective
    out = with_drop_objectives(profile(), state(), catalog())
    spec, row = next_collect_objective(out, state(), 1961)
    assert spec.entry in (7293, 2589) and not row.done


def test_a_profile_that_already_matches_is_left_alone():
    from dataclasses import replace
    p = profile()
    full = replace(p, quests=(QuestSpec(1961, 'Gathering Materials', (
        ObjectiveSpec('CollectItem', 2589, 10, DALARAN, ()), p.quests[0].objectives[0])),))
    assert with_drop_objectives(full, state(), catalog()) is full
