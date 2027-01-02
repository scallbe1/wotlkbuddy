"""The operator 20261230: complete quests instead of taking on more, and put off a quest until he is 4-5 levels above it."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import group_quests, leveling_plan as lp, pace
from wotlkbuddy.questing.goal_commitment import current_goal, remember_goal
from wotlkbuddy.questing.profile import OrderStep, QuestingProfile
from wotlkbuddy.questing.quest_batching import active_delivery_deferrals


def quest(qid, level, complete=False, rows=1):
    return NS(quest_id=qid, level=level, complete=complete, title=f'Q{qid}', failed=False,
              objectives=tuple(NS(index=i, done=False, kind='item', description='x: 0/1') for i in range(rows)))


def mage(level, *journal):
    return NS(player=NS(level=level, guid='g', dead=False, in_combat=False), quests=journal, quest_completions=(),
              truncated=False)


@pytest.fixture
def world(monkeypatch):
    """What can be done of his log on the other continent, and what there is to take: {(continent, own stage): {quest: level}}."""
    plan = lp.use('Undead', 'Mage')
    pace.reset()
    table = NS(there={}, new={}, plan=plan)
    monkeypatch.setattr(pace, 'doable_there', lambda plan, state, map_id, waiting: [
        (m, ids) for m, quests in table.there.items() if m != map_id
        and (ids := {q.quest_id for q in pace.unfinished(state, waiting)} & quests - pace._now.misjudged)])

    def open_quests(stage, state, db, above=0, beside=None):
        levels = table.new.get(stage.first, {})
        return frozenset(q for q, level in levels.items() if lp.fits(level, state.player.level, above)
                         and level+pace._now.below <= state.player.level)
    monkeypatch.setattr(lp, 'open_quests', open_quests)
    yield table
    pace.reset()
    lp.use(None, None)


def here(*ids):
    return NS(quests=tuple(NS(quest_id=i, objectives=()) for i in ids), steps=())


def step(world, state, *ids, map_id=1, log=lambda _: None):
    chosen = pace.settle(world.plan, here(*ids), state, None, map_id, log=log)
    return pace._now.below, pace._now.source, pace._now.map_id, {q for _, quests in chosen for q in quests} or None


def test_his_own_quests_come_before_new_ones(world):
    world.new = {30: {1: 26}}
    said = []
    assert step(world, mage(31, quest(7, 28), quest(8, 30)), 7, 8, log=said.append)[:3] == (3, 'log', 1)
    assert pace.finishing() and said == ["Quest plan: Finishing the quests he has first: 'Q7'"]
    assert group_quests.waits_for_level(8, 31) == 33 and group_quests.waits_for_level(7, 31) is None


def test_easy_new_ones_come_before_his_own_hard_ones(world):
    world.new = {30: {1: 27}}
    hard = quest(8, 30)
    assert step(world, mage(31, hard), 8) == (4, 'here', 1, {1})
    assert not pace.finishing()
    world.new = {}
    assert step(world, mage(31, hard), 8)[:2] == (1, 'log')             # nothing easier is left: now that one


def test_he_crosses_for_two_of_his_quests_and_not_for_one(world):
    world.there = {0: {5, 6}}
    world.new = {30: {1: 26}}
    assert step(world, mage(31, quest(5, 28), quest(6, 26)))[:3] == (3, 'log', 0)
    assert lp.wanted_map(mage(31), 1, None) == 0
    assert step(world, mage(31, quest(5, 28)))[:3] == (4, 'here', 1)
    world.new = {}
    assert step(world, mage(31, quest(5, 28)))[:3] == (2, 'log', 0)     # nothing easier to take


def test_no_new_quests_on_the_other_continent_while_there_are_some_here(world):
    world.new = {27: {1: 27}, 30: {2: 29}}
    assert step(world, mage(31)) == (2, 'here', 1, {2})
    world.new = {27: {1: 27}}
    assert step(world, mage(31)) == (-2, 'any', 0, {1})


def test_what_he_came_for_in_vain_does_not_send_him_again(world):
    world.there = {0: {5, 6}, 1: {5, 6}}
    state = mage(31, quest(5, 28), quest(6, 26))
    assert step(world, state)[2] == 0
    step(world, state, map_id=0)                                        # neither can be done here after all
    assert step(world, state, map_id=1)[:3] == (None, None, None)


def test_a_message_for_a_place_far_above_him_waits():
    lp.use('Undead', 'Mage')
    marsh, near = quest(1947, 38, rows=0), quest(1, 32, rows=0)
    assert active_delivery_deferrals(NS(), mage(31, marsh, near)) == (1432, 1947)
    assert active_delivery_deferrals(NS(), mage(36, marsh)) == ()
    lp.use(None, None)
    assert active_delivery_deferrals(NS(), mage(31, marsh)) == ()


def test_a_quest_put_off_is_no_goal_to_finish_first(world):
    args, hard = NS(_goal_memory={}, _quest_deferrals={}), quest(8, 30)
    remember_goal(args, mage(31, hard), 8, 'objective')
    world.new = {30: {1: 27}}
    step(world, mage(31, hard), 8)
    assert current_goal(args, mage(31, hard)) is None


def test_new_quests_only_from_whoever_stands_beside_him():
    def giver(qid, x):
        return OrderStep('pickup', quest_id=qid, name='x', entry=1, giver_type='object', world_position=Vec3(x, 0, 0))
    profile = QuestingProfile('zone', 'x', (), (), (giver(1, 50), giver(2, 300), OrderStep('turnin', quest_id=3)), .2, 2, ())
    left = pace.beside(profile, mage(31), None, 1, Vec3(0, 0, 0))
    assert [s.quest_id for s in left.steps] == [1, 3]


def test_without_a_plan_nothing_waits():
    lp.use('Undead', 'Mage')
    pace._now.below, pace._now.levels = 4, {8: 30}
    lp.use('Troll', 'Mage')
    assert pace.level_for(8) == 0


def test_a_level_is_a_bigger_step_for_a_beginner():
    """Fish, level 6, walked past Deathguard Simmer (a level 7 quest) without a word (live 20261231-013525)."""
    assert [pace.well_below(level) for level in (1, 6, 12, 20, 27, 31, 58)] == [0, 1, 2, 3, 4, 4, 4]
    assert pace.steps(6)[:3] == ((0, 'log'), (1, 'here'), (0, 'here')) and pace.steps(31)[0] == (3, 'log')


def test_from_somebody_beside_him_he_also_takes_what_he_will_do_soon(world):
    lp_levels = {365: 7, 370: 9, 371: 12, 4904: 29}
    step(world, mage(6, quest(8, 5)), 8)
    pace._now.levels.update(lp_levels)
    assert group_quests.not_for_him(365, 6) and group_quests.takes(365, 6)
    assert group_quests.takes(370, 6) and not group_quests.takes(371, 6)
    pace._now.room = False                                              # his log is filling up
    assert group_quests.takes(365, 6) and not group_quests.takes(370, 6)
    pace._now.room = True
    assert not group_quests.takes(4904, 31)                             # held until 34 by the plan
    lp.use(None, None)
    pace.reset()
    assert group_quests.takes(365, 6)                                   # no plan: nothing waits


def test_he_says_which_easier_ones_he_goes_for_and_what_waits(world):
    """The operator 20270101: 'Why is our Goal currently to "pick up quests"? We have 6 quests to do in our log'."""
    world.new = {16: {1: 14}}
    said = []
    step(world, mage(18, quest(8, 17), quest(9, 18)), 8, 9, log=said.append)
    assert said == ['Quest plan: Easier quests first, level 15 or lower: quest 1. In his log and waiting: 2 of level 17 and 18']


def test_quests_to_hand_in_over_there_are_a_reason_to_cross(world, monkeypatch):
    """The operator 20270101: 'the only reason to cross continents is to do quests'."""
    from wotlkbuddy.questing import journal_profiles
    monkeypatch.setattr(journal_profiles, '_there', {1: 0, 2: 0})
    one, two, mine = quest(1, 15, complete=True), quest(2, 18, complete=True), quest(7, 18)
    said = []
    assert step(world, mage(21, one, two), log=said.append)[1:3] == ('log', 0)
    assert said == ["Quest plan: Going to the other continent for quests he has: 'Q1', 'Q2'"]
    assert step(world, mage(21, one, two, mine), 7)[1:3] == ('log', 1), 'what he can do here comes first'
    world.there = {0: {7}}
    assert step(world, mage(21, one, mine))[1:3] == ('log', 0), 'one to finish and one to hand in'
    world.there, world.new = {}, {24: {9: 17}}
    first = world.plan.stages[world.plan.at(21)].first
    world.new = {first: {9: 17}}
    assert step(world, mage(21, one))[1:3] == ('here', 1), 'a quarter of an hour for one is no bargain'
    world.new = {}
    assert step(world, mage(21, one))[1:3] == ('log', 0), 'unless nothing is left here'


def test_when_nothing_comes_of_the_quest_he_stays_for_the_others_have_their_turn(world):
    from wotlkbuddy.questing.quest_priority import active_deferrals
    me, memory, said = mage(21, quest(7, 18), quest(8, 21)), {}, []
    assert step(world, me, 7, 8)[:2] == (3, 'log')
    assert pace.nothing_came_of_it(memory, said.append) and "'Q7'" in said[0]
    assert set(active_deferrals(me, memory)) == {7}
    pace.settle(world.plan, here(7, 8), me, None, 1, waiting=active_deferrals(me, memory))
    assert pace._now.below < 3 and group_quests.waits_for_level(8, 21) is None
    assert pace.nothing_came_of_it(memory, said.append) and set(active_deferrals(me, memory)) == {7, 8}
    assert not pace.nothing_came_of_it(memory, said.append)
