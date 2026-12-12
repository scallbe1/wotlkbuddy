"""Proving Allegiance: candle from the crate (431), hand it in at Lillith's
Dinner Table (410), which summons Lillith Nefara; kill her."""
from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import summon_quests as S

XML = {
    409: '<Quest id="409" title="Proving Allegiance" level="12"><Requirements/>'
         '<Receiver kind="creature" entry="1497" name="Gunther Arcanus"/>'
         '<Giver kind="creature" entry="1497" name="Gunther Arcanus"/><Objectives>'
         '<Objective type="creature_credit" entry="1946" count="1" name="Lillith Nefara"/></Objectives></Quest>',
    431: '<Quest id="431" title="Candles of Beckoning" level="10"><Requirements/>'
         '<Receiver kind="gameobject" entry="1586" name="Crate of Candles"/>'
         '<Giver kind="gameobject" entry="1586" name="Crate of Candles"/><Objectives>'
         '<Objective type="no_numeric_objective"/></Objectives></Quest>',
    410: '<Quest id="410" title="The Dormant Shade" level="10"><Requirements/>'
         '<Receiver kind="gameobject" entry="1557" name="Lillith\'s Dinner Table"/>'
         '<Giver kind="gameobject" entry="1557" name="Lillith\'s Dinner Table"/><Objectives>'
         '<Objective type="collect_item" entry="3080" count="1" name="Candle of Beckoning"/></Objectives></Quest>',
}
CATALOG = NS(records={q: ET.fromstring(x) for q, x in XML.items()})

def journal(done=False, level=12, others=()):
    row = NS(description=f'Lillith Nefara slain: {int(done)}/1', done=done)
    quests = (NS(quest_id=409, title='Proving Allegiance', level=level, complete=done, objectives=(row,)),
              *others)
    return NS(player=NS(guid='g', level=18, dead=False, in_combat=False), quests=quests)

HERE = NS(map_id=0, position=Vec3(2560, -40, 33))

def test_the_bundled_mechanics_describe_proving_allegiance():
    objects, rewards, summons = S.load_mechanics()
    assert (410, 1557) == (summons[1946][0][0], summons[1946][0][3])
    assert (3080, 1) in rewards[431] and objects[(1557, 0)] and objects[(1586, 0)]

def test_the_plan_takes_the_candle_then_the_table_then_lillith():
    plan = S.pending_summon(journal(), HERE, CATALOG, {})
    assert [p.quest_id for p in plan.providers] == [431] and plan.providers[0].item == 3080
    assert plan.summoner.quest_id == 410 and plan.summoner.object_name == "Lillith's Dinner Table"
    assert plan.target_entry == 1946 and plan.summon_point.distance_to(Vec3(2471.2, 15.4, 24.0)) < 1

def test_no_plan_once_lillith_is_dead_or_a_lower_quest_waits():
    assert S.pending_summon(journal(done=True), HERE, CATALOG, {}) is None
    lower = NS(quest_id=1, title='x', level=8, complete=False, objectives=())
    assert S.pending_summon(journal(others=(lower,)), HERE, CATALOG, {}) is None
    assert S.pending_summon(journal(), HERE, CATALOG, {('g', 409): 2}) is None

def test_run_takes_the_provider_only_when_the_item_is_missing():
    plan = S.pending_summon(journal(), HERE, CATALOG, {})
    counts = iter([0, 1])
    taken, chat = [], []
    driver = NS(chat=chat.append)
    state = NS(tracked_item_id=3080, tracked_item_count=None)

    def cap():
        state.tracked_item_count = next(counts, 1)
        return state
    S.run_summon(plan, cap=cap, driver=driver, log=lambda _: None,
                 take_at_object=lambda q: taken.append(q.quest_id), fight=lambda p: 'fought',
                 sleep=lambda _: None)
    assert taken == [431, 410] and '/wbttrack 3080' in chat

def test_the_object_dialog_lists_accepts_and_takes_the_reward():
    step = NS(quest_id=431, name='Candles of Beckoning', npc_name='Crate of Candles')
    option = NS(source='greeting', index=1, title='Candles of Beckoning', ui_button=None)
    frames = iter([
        NS(dialog=NS(kind='greeting', title='', quest_id=0), available_quest_menu=(option,), quest_menu=()),
        NS(dialog=NS(kind='detail', title='Candles of Beckoning', quest_id=431)),
        NS(dialog=NS(kind='reward', title='Candles of Beckoning', quest_id=431, required_money=0,
                     reward_choices=0)),
        NS(dialog=NS(kind='none', title='', quest_id=0))])
    chat = []
    clock = iter(range(1000))
    S.object_quest_dialog(step, initial=None, capture=lambda: next(frames),
                          driver=NS(chat=chat.append, emergency_stop_requested=lambda: False,
                                    wow_is_foreground=lambda: True),
                          log=lambda _: None, sleep=lambda _: None, now=lambda: next(clock) * .1)
    assert chat == ['/run SelectAvailableQuest(1)', '/run AcceptQuest()', '/run GetQuestReward(0)']

def test_the_fight_walks_to_the_summon_point_and_attacks_her():
    plan = S.pending_summon(journal(), HERE, CATALOG, {})
    frames = iter([journal(), journal(), journal(done=True)])
    walked, attacked = [], []
    at = iter([[], [NS(entry=1946, guid='L', position=Vec3(2472, 16, 24), health=600)]])
    S.fight_summoned(plan, cap=lambda: next(frames),
                     position=lambda s: NS(position=Vec3(2560, -40, 33)),
                     census=lambda s, w: next(at), walk=lambda s, w, p: walked.append(p),
                     engage=lambda s, t: attacked.append((t.guid, t.name)), defend=None,
                     log=lambda _: None, sleep=lambda _: None)
    assert walked == [plan.summon_point] and attacked == [('L', 'Lillith Nefara')]
