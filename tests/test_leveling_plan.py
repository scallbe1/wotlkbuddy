"""The operator, 20261229: 'develop a most efficient plan' for an Undead Mage from 1 to 58; 'yes build that order'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy import cli
from wotlkbuddy.live.xp_log import XpLog, gained
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import crossing, group_quests, leveling_plan as lp, missed_quests
from wotlkbuddy.questing.profile import bundled_questing_profiles, load_questing_profile

ROOT = bundled_questing_profiles()


def mage(level, *journal, done=(), race='Scourge', cls='MAGE'):
    return NS(player=NS(level=level, name='x', guid='g', dead=False, in_combat=False),
              resources=NS(race_token=race, class_token=cls), truncated=False,
              quests=tuple(NS(quest_id=q, complete=False, objectives=()) for q in journal),
              quest_completions=tuple((q, True) for q in done))


@pytest.fixture
def plan():
    return lp.use('Undead', 'Mage')


@pytest.fixture
def quests(monkeypatch):
    """Sets which quests are open in which stage: {first level of the stage: {quest: its level}}."""
    def put(table):
        monkeypatch.setattr(lp, 'open_quests', lambda stage, state, db, above=0: frozenset(
            q for q, level in table.get(stage.first, {}).items() if lp.fits(level, state.player.level, above)))
    return put


def test_every_level_has_its_stage_and_every_zone_its_quests(plan):
    assert [plan.stages[plan.at(level)].first <= level <= plan.stages[plan.at(level)].last for level in range(1, 59)] == [True]*58
    for stage in plan.stages:
        for name, only in stage.zones:
            taken = {s.quest_id for p in lp.profiles(name) for s in lp.loaded(p).steps if s.kind == 'pickup'}
            assert taken and (only is None or only <= taken), name


def test_only_the_character_it_was_made_for_follows_it():
    assert lp.plan_for('Undead', 'Mage') is not None
    assert lp.plan_for('Troll', 'Mage') is None and lp.plan_for('Undead', 'Warlock') is None
    chosen = cli._choose_live_profile(ROOT, mage(13, race='Troll'), print, 1)
    assert 'Barrens' in chosen.name and lp.active() is None
    profile = NS(steps=())
    assert lp.with_stage(profile, mage(13), 1, None, print) is profile


def test_quests_left_out_and_quests_that_wait(plan):
    assert group_quests.is_group_quest(461) and group_quests.not_for_him(461, 58)       # The Hidden Niche
    assert group_quests.is_group_quest(435) and not group_quests.is_group_quest(421)    # Silverpine: only the quick ones
    assert group_quests.waits_for_level(498, 26) == 27 and group_quests.waits_for_level(498, 27) is None
    lp.use('Troll', 'Mage')
    assert not group_quests.is_group_quest(461) and group_quests.waits_for_level(498, 26) is None


def test_he_stays_on_this_continent_while_there_is_something_to_do(plan, quests):
    here = {30: {1: 29}, 32: {2: 33}, 39: {3: 31, 4: 31}, 27: {5: 27}}
    quests(here)
    assert lp.quests_now(plan, mage(30), None, 1)[0].first == 30
    here[30] = {1: 32}                                                  # two above him, but at hand
    assert lp.quests_now(plan, mage(30), None, 1) == (plan.stages[plan.at(30)], {1})
    here[30] = {}
    assert lp.quests_now(plan, mage(31), None, 1)[0].first == 32
    here[32] = {}
    assert lp.quests_now(plan, mage(31), None, 1)[0].first == 39        # nothing is left over here
    assert lp.quests_now(plan, mage(31), None, 0)[0].first == 27        # and the nearest when he is there
    quests({})
    assert lp.quests_now(plan, mage(31), None, 1) == (None, frozenset())


def test_the_zeppelin_at_27(plan, quests):
    quests({21: {1: 26}, 27: {2: 27}})
    nothing = NS(quests=(), steps=())
    assert crossing.due(nothing, mage(26), 1, ROOT) is None
    assert crossing.due(nothing, mage(27), 1, ROOT).to_map == 0         # his level's own stage is over there
    assert crossing.due(nothing, mage(27), 0, ROOT) is None


def test_a_quest_set_aside_does_not_keep_him_here(plan, quests):
    quests({27: {2: 27}})
    quest = NS(quest_id=7, objectives=(NS(kind='CollectItem', entry=1),))
    state = mage(27, 7)
    state.quests[0].objectives = (NS(done=False, kind='item', description='x: 0/1'),)
    profile = NS(quests=(quest,), steps=())
    assert crossing.due(profile, state, 1, ROOT) is None
    assert crossing.due(profile, state, 1, ROOT, waiting=(7,)).to_map == 0


def test_the_quests_of_the_stage_come_whole_and_no_others(plan, quests):
    quests({30: {1104: 28}})
    base = load_questing_profile(lp.first_profile(plan, 30, 1))
    had = {s.quest_id for s in base.steps if s.kind == 'pickup'}
    assert len(had) > 3
    said = []
    out = lp.with_stage(base, mage(30, 5147), 1, None, said.append)
    assert [s.quest_id for s in out.steps if s.kind == 'pickup'] == [1104]
    assert [s.quest_id for s in out.steps if s.kind == 'turnin' and s.quest_id == 1104] == [1104]
    assert sum(q.quest_id == 1104 for q in out.quests) == 1
    assert {s.quest_id for s in out.steps if s.quest_id > 0} <= {1104, 5147}    # what he has stays
    assert said == ['Undead Mage 1-58: 1 quests to take in Thousand Needles, Stonetalon Mountains, Ashenvale']


def test_an_item_he_may_find_some_day_does_not_hold_him_in_the_stage(plan):
    steps = {s.quest_id: s for p in lp.profiles('Thousand Needles') for s in lp.loaded(p).steps if s.kind == 'pickup'}
    db = type('Db', (), {'path': None, 'find': lambda self, entry, map_id, limit: []})()
    assert not lp.giver_stands(steps[4881], db, 1)                      # Assassination Note, an item


def test_the_next_zone_may_be_any_way_off(plan):
    step = NS(kind='pickup', quest_id=1058, supported=True, npc_name="Jin'Zil", entry=9, giver_type='object',
              world_position=Vec3(9000, 0, 0), conditions=(), name='x')
    profile = NS(steps=(step,), quests=())
    state = mage(30)
    here = NS(map_id=1, position=Vec3(0, 0, 0))
    offers = missed_quests.recovery_offers(profile, state, here, NS(path=None), {}, now=0, metadata={
        1058: NS(level=30, previous=0, minimum=1)}, radius=float('inf'))
    assert [o.quest_ids for o in offers] == [{1058}]


@pytest.mark.parametrize('text', [
    '<LevelingPlan name="a" race="b" class="c"/>',
    '<LevelingPlan name="a" race="b" class="c"><Stage from="1" to="9" continent="Kalimdor"><Zone name="Nowhere"/></Stage></LevelingPlan>',
    '<LevelingPlan name="a" race="b" class="c"><Stage from="2" to="9" continent="Kalimdor"><Zone name="Durotar"/></Stage></LevelingPlan>',
    '<LevelingPlan name="a" race="b" class="c"><Stage from="1" to="9" continent="Mars"><Zone name="Durotar"/></Stage></LevelingPlan>',
])
def test_a_plan_with_a_mistake_says_so(tmp_path, text):
    path = tmp_path/'x.xml'
    path.write_text(text)
    with pytest.raises(lp.PlanError, match='x.xml'):
        lp.load(path)


def frame(level, xp, full=1000, guid='g'):
    return NS(player=NS(level=level, guid=guid), player_xp=xp, player_xp_max=full, truncated=False)


def test_xp_from_quests_and_from_kills_is_told_apart():
    assert gained(frame(30, 100), frame(30, 350)) == 250
    assert gained(frame(30, 900), frame(31, 50)) == 150                 # over a new level
    assert gained(frame(30, 900), frame(32, 50)) == gained(frame(30, 1), frame(30, 9, guid='h')) == 0
    assert gained(frame(30, None), frame(30, 5)) == 0
    clock, said = [0.], []
    log = XpLog(now=lambda: clock[0])
    log.note(frame(30, 100))
    log.report(said.append)
    log.note(frame(30, 700))
    assert log.hand_in(frame(30, 300), frame(30, 700)) == '400 XP; '
    clock[0] = 3600.
    log.report(said.append)
    log.report(said.append)
    assert said == ['XP this run: 600 in 1.0 hours (600 an hour), 400 of it from 1 quests; level 30, 700 of 1,000 to the next']
    log.note(frame(31, 50))
    log.report(said.append)                                             # a new level is said at once
    assert len(said) == 2 and 'level 31' in said[1]
    log.start()
    log.report(said.append, final=True)
    assert len(said) == 2


def test_a_quest_that_no_longer_pays_in_full_is_not_taken(plan, monkeypatch):
    """The operator 20261231, level 14, on two level 8 quests of Durotar: 'is that optimal for us?'"""
    from wotlkbuddy.questing import givers_on_the_way as way, quest_metadata, realm_profile
    assert not lp.fits(8, 14) and lp.fits(9, 14) and lp.fits(16, 14) and lp.fits(-1, 14)

    class Catalog(dict):
        records = {q: {'level': str(level), 'title': f'Q{q}'} for q, level in ((1, 8), (2, 9))}

        def discovery_eligible(self, *a, **k):
            return True
    catalog = Catalog({q: NS(level=int(r['level'])) for q, r in Catalog.records.items()})
    seen = []
    monkeypatch.setattr(quest_metadata, 'metadata_for', lambda db: catalog)
    monkeypatch.setattr(realm_profile, 'local_relation_step', lambda node, *a: seen.append(node['title']))
    way._known.clear()
    way.known_givers(mage(14), None, NS(map_id=1))
    way._known.clear()
    assert seen == ['Q2']
