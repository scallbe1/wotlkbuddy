"""Quests a zone profile names without a working plan are planned from the realm's tables."""
from dataclasses import replace

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.questing import quest_ways as qw
from wotlkbuddy.questing.combat import next_kill_objective
from wotlkbuddy.questing.profile import ObjectiveSpec, OrderStep, QuestingProfile, QuestSpec, Source
from wotlkbuddy.questing.session_objectives import select_objective
from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase
from types import SimpleNamespace as NS

EMPTY = QuestingProfile('zone', '', (), (), (), 0, 0, ())
BARRENS, STONETALON = Vec3(-4095, -2310, 92), Vec3(900, 920, 104)


@pytest.fixture(scope='module')
def db():
    from pathlib import Path
    with CreatureSpawnDatabase(Path('datadb/CreatureSpawns.db')) as opened:
        yield opened


def quest(quest_id, *rows, level=22):
    return QuestRecord(quest_id, level, False, 'A quest', tuple(
        QuestObjective(i, text.endswith('!'), kind, text.rstrip('!')) for i, (kind, text) in enumerate(rows, 1)))


def mage(*quests):
    return NS(truncated=False, quests=quests, quest_completions=(), tracked_item_id=None, tracked_item_name=None,
              player=NS(guid='me', level=30, dead=False, in_combat=False, name='x'),
              resources=NS(race_token='Scourge', class_token='MAGE'))


def chosen(profile, state, where):
    return select_objective(NS(only='objectives'), profile, state, where)[:2]


def test_a_step_without_a_definition_is_planned(db):
    """The guide says 'collect 6 Nitroglycerin' and never from whom."""
    state = mage(quest(846, ('item', 'Nitroglycerin: 0/6'), ('item', 'Wood Pulp: 0/6'), ('item', 'Sodium Nitrate: 0/6')))
    here = NS(map_id=1, position=BARRENS)
    bare = replace(EMPTY, steps=(OrderStep('objective', quest_id=846, entry=5017, count=6, objective_type='CollectItem'),))
    assert chosen(bare, state, here)[1] is None
    mode, target = chosen(qw.with_quest_ways(bare, state, here, db), state, here)
    assert mode == 'collect' and target.quest_id == 846 and target.sources


def test_kills_come_first_and_then_what_is_left(db):
    """Gann's Reclamation: the guide forgets the 15 Excavators."""
    here = NS(map_id=1, position=BARRENS)
    rows = lambda a, b: (('monster', f"Bael'dun Excavator slain: {a}"), ('monster', f"Bael'dun Foreman slain: {b}"),
                         ('item', "Khazgorm's Journal: 0/1"))
    state = mage(quest(843, *rows('3/15', '0/5')))
    profile = qw.with_quest_ways(EMPTY, state, here, db)
    assert [o.entry for q in profile.quests for o in q.objectives] == [3374, 3375]
    assert chosen(profile, state, here)[0] == 'kill'
    # The hunt ends its stage when both are done, though the quest is not.
    assert next_kill_objective(profile, mage(quest(843, *rows('15/15!', '5/5!'))), 843) is None
    state = mage(quest(843, *rows('15/15!', '5/5!')))
    assert chosen(qw.with_quest_ways(profile, state, here, db), state, here)[0] == 'collect'


def test_a_plan_that_works_is_left_alone(db):
    here = NS(map_id=1, position=Vec3(2068, -1190, 91))
    state = mage(quest(25, ('monster', 'Befouled Water Elemental slain: 4/12'), ('event', 'Scout the gazebo')))
    spec = ObjectiveSpec('KillMob', 3917, 12, (), (here.position,))
    profile = replace(EMPTY, quests=(QuestSpec(25, 'x', (spec,)),), steps=(
        OrderStep('objective', quest_id=25, entry=3917, count=12, objective_type='KillMob'),))
    assert qw.with_quest_ways(profile, state, here, db) == profile


def test_droppers_are_of_the_same_zone_and_the_lowest_levels():
    """The operator 20261226: 'you'd only want to kill them in the same zone and the lowest level ones'."""
    guide = tuple(Source('mob', e) for e in (3752, 3754, 3755, 3757, 3758, 3759))
    spec = ObjectiveSpec('CollectItem', 5481, 16, guide, ())
    out = qw.lowest_droppers(replace(EMPTY, quests=(QuestSpec(6441, 'Satyr Horns', (spec,)),)))
    kinds = {s.entry for s in out.quests[0].objectives[0].sources}
    assert {3758, 3759, 3762, 3763} <= kinds            # the camp of 25 to 27
    assert not kinds & {3752, 3754, 3755, 3757}         # the Xavian, 28 to 30


def test_before_accepting_every_row_must_have_a_way(db):
    from wotlkbuddy.questing.quest_metadata import metadata_for
    records, here = metadata_for(db).records, NS(map_id=1, position=BARRENS)
    assert len(qw.plan_before_accepting(records[843], db, here)) == 3
    assert qw.plan_before_accepting(records[4966], db, here) is None       # protect Kanati Greycloud
    assert qw.plan_before_accepting(records[843], db, NS(map_id=0, position=BARRENS)) is None


def test_those_a_profile_names_stay_up_to_his_level():
    """Live 20261231-054609: at 10, the Zealots beside Captain Perrine drop the rings too."""
    named = tuple(Source('mob', e) for e in (1535, 1536, 1537, 1538, 1539, 1540))
    profile = replace(EMPTY, quests=(QuestSpec(374, 'Proof of Demise', (ObjectiveSpec('CollectItem', 2875, 10, named, ()),)),))
    kinds = lambda level: [s.entry for s in qw.lowest_droppers(profile, level).quests[0].objectives[0].sources]
    assert kinds(0) == [1535] and kinds(10) == [1535, 1536, 1537, 1538, 1539, 1540][:len(kinds(10))]
    assert {1536, 1537} <= set(kinds(9)) and 1540 not in kinds(9)
