"""Quests done with an item of their own or by talking, and the items they need first."""
from types import SimpleNamespace as NS

import pytest

from test_quest_ways import EMPTY
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import use_quests as uq
from wotlkbuddy.questing.object_prerequisites import bag_journal

FLASK, PIKE, MUISEK, WIFE, ISHAMUHALE = 1944, 2932, 3125, 4921, 882


def quest(quest_id, text='Something: 0/1', done=False, complete=False):
    return QuestRecord(quest_id, 26, complete, 'A quest', (QuestObjective(1, done, 'item', text),))


class World:
    """A journal, bags, and what using the item does."""
    def __init__(self, record, on_use=lambda w: None, mobs=(), bags=None):
        self.record, self.on_use, self.mobs, self.bags = record, on_use, list(mobs), dict(bags or {})
        self.used, self.walked, self.struck, self.selected, self.time, self.said = [], [], [], None, 0., []
        self.at, self.dead, self.combat = Vec3(0, 0, 0), False, False

    def cap(self):
        return NS(quests=(self.record,), player=NS(guid='me', level=30, dead=self.dead, in_combat=self.combat))

    def use(self, item):
        self.used.append((item, self.selected))
        self.on_use(self)

    def finish(self):
        self.record = quest(self.record.quest_id, 'Something: 1/1', True, True)

    def go(self, point):
        self.walked.append(point)
        self.at = point

    def strike(self, state, mob):
        self.struck.append(mob.entry)
        mob.health = 0

    def sleep(self, seconds):
        self.time += seconds

    def run(self, errand, fetch=lambda *_: False):
        def select(state, mob):
            self.selected = mob.guid
            return True
        return uq.run_errand(errand, have=lambda i: self.bags.get(i, 0), use_item=self.use, fetch=fetch,
                             visit=lambda e: self.said.append(e), cap=self.cap,
                             position=lambda s: NS(position=self.at, map_id=1),
                             census=lambda s, w: self.mobs, defend=lambda s: None, strike=self.strike,
                             rest=lambda s: s, select=select, collect=lambda s: None, log=lambda _: None,
                             sleep=self.sleep, walk_to=self.go)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    time = iter(range(0, 10**6, 2))
    monkeypatch.setattr(uq, 'monotonic', lambda: next(time))
    monkeypatch.setitem(uq.after_use.__kwdefaults__, 'now', lambda: next(time))
    monkeypatch.setitem(uq.after_use.__kwdefaults__, 'sleep', lambda _: None)


def errand(world, quest_id, spots=(Vec3(5, 0, 0), Vec3(90, 0, 0)), index=0):
    return uq.Errand(world.record, uq.quest_uses()[quest_id][index], tuple((s, 5.) for s in spots), 5.)


def mob(entry, guid, x=10., health=100):
    return NS(entry=entry, guid=guid, health=health, position=Vec3(x, 0, 0), name='')


def test_the_flask_is_filled_at_the_moonwell():
    world = World(quest(FLASK), World.finish, bags={7269: 1})
    assert world.run(errand(world, FLASK))
    assert world.walked == [Vec3(5, 0, 0)] and world.used == [(7269, None)]


def test_a_place_where_nothing_happens_is_left_for_the_next_one():
    world = World(quest(FLASK), lambda w: len(w.used) == 2 and w.finish(), bags={7269: 1})
    assert world.run(errand(world, FLASK))
    assert len(world.walked) == 2


def test_what_the_item_calls_up_is_killed():
    world = World(quest(ISHAMUHALE), lambda w: w.mobs.append(mob(3257, 'g')), bags={10338: 1})
    kill = world.strike
    world.strike = lambda s, m: (kill(s, m), world.finish())
    assert world.run(errand(world, ISHAMUHALE))
    assert world.struck == [3257]


def test_the_vessel_takes_a_dead_dragon_so_a_living_one_is_killed_first():
    world = World(quest(MUISEK), World.finish, mobs=[mob(5276, 'a')], bags={9620: 1})
    assert world.run(errand(world, MUISEK))
    assert world.struck == [5276] and world.used == [(9620, 'a')]


def test_twenty_skulls_are_collected_before_the_pike_is_made():
    world, asked = World(quest(PIKE), World.finish, bags={15002: 1, 9320: 3}), []

    def fetch(errand, item, enough):
        asked.append((item, enough))
        world.bags[item] = enough
        return True
    assert world.run(errand(world, PIKE), fetch)
    assert asked == [(9320, 20)] and world.used == [(15002, None)]


def test_nothing_is_used_when_the_item_cannot_be_had():
    world = World(quest(ISHAMUHALE))
    assert not world.run(errand(world, ISHAMUHALE))
    assert not world.used and not world.walked


def test_only_as_many_as_the_open_rows_want():
    world = World(quest(ISHAMUHALE, 'Totem: 2/9'))
    assert uq.needed(errand(world, ISHAMUHALE)) == [(10338, 1, 7)]


def test_talking_goes_line_after_line_until_the_journal_moves():
    world, said = World(quest(WIFE, "Find Mankrik's Wife")), []
    lines = {0: 'You inspect the body.', 1: 'You go on.'}

    def cap():
        state = world.cap()
        return NS(**vars(state), dialog=NS(kind='gossip'), gossip_services_complete=True,
                  gossip_services=(NS(index=1, kind='gossip', text=lines[min(len(said), 1)]),))

    def chat(command):
        said.append(command)
        if len(said) == 2:
            world.finish()
    driver = NS(interact=lambda: None, chat=chat)
    assert uq.talk(errand(world, WIFE), cap(), cap=cap, driver=driver, log=lambda _: None, sleep=lambda _: None)
    assert said == ['/run SelectGossipOption(1)']*2


def spawns(*points):
    return NS(find=lambda entry, map_id, limit: [NS(position=p) for p in points])


def pending(record, busy=False, map_id=1, **kw):
    state = NS(quests=(record,), player=NS(guid='me', level=30))
    return uq.pending_errands(state, NS(position=Vec3(0, 0, 0), map_id=map_id), spawns(Vec3(30, 40, 0)),
                              busy=lambda q: busy, **kw)


def test_only_open_quests_on_this_map_without_other_work():
    assert [e.use.how for e in pending(quest(WIFE))] == ['talk'] and pending(quest(WIFE))[0].yards == 50
    assert pending(quest(FLASK)) and not pending(quest(FLASK), map_id=0)
    assert not pending(quest(WIFE), busy=True)
    assert not pending(quest(WIFE, complete=True))
    assert not pending(quest(WIFE), skip={WIFE})


def test_a_quest_that_does_not_move_is_left_after_three_tries(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.quest_ways.works', lambda *_: False)
    monkeypatch.setattr('wotlkbuddy.questing.scout_quests.comes_first', lambda a, p, s, c, e: e[0][2] if e else None)
    monkeypatch.setattr('wotlkbuddy.questing.goal_commitment.remember_goal', lambda *_: None)
    world, args = World(quest(FLASK)), NS()

    def go():
        return uq.maybe_run_errand(args, profile=None, state=world.cap(), current=NS(position=Vec3(0, 0, 0), map_id=1),
                                   cap=world.cap, driver=None, nav=None, db=None, pid=1, report={}, log=lambda _: None,
                                   run=lambda errand, **_: False)
    assert [go() for _ in range(5)] == [True, True, True, False, False]


def test_the_hunt_reads_the_bags_as_if_the_journal_asked(monkeypatch):
    from wotlkbuddy.questing import object_prerequisites as op
    monkeypatch.setattr(op, 'replace', lambda s, **c: NS(**{**vars(s), **c}))
    read = lambda state: bag_journal(lambda: state, 'me', PIKE, 9320, 'Witherbark Skull', 20)()
    state = NS(truncated=False, player=NS(guid='me', dead=False), tracked_item_id=9320, tracked_item_count=4,
               tracked_item_name='', quests=(quest(PIKE),))
    row = read(state).quests[0].objectives[0]
    assert (row.description, row.done) == ('Witherbark Skull: 4/20', False)
    state.tracked_item_count = 25
    assert read(state).quests[0].complete
    state.tracked_item_name = 'Linen Cloth'
    with pytest.raises(LiveControlError):
        read(state)


def test_every_way_can_be_read():
    for quest_id, uses in uq.quest_uses().items():
        for use in uses:
            assert use.how in ('at', 'on', 'corpse', 'mix', 'talk')
            assert (use.places if use.how == 'at' else use.parts if use.how == 'mix' else use.who), quest_id
            assert (use.item == 0) == (use.how == 'talk')


@pytest.mark.parametrize('quest_id,item,count,by', [(PIKE, 9320, 20, 'hunt'), (3909, 11242, 1, 'pick')])
def test_the_ordinary_work_fetches_the_item(monkeypatch, quest_id, item, count, by):
    from pathlib import Path
    from wotlkbuddy.questing import fetch_items as fi, object_prerequisites as op, summon_quests
    from wotlkbuddy.questing.quest_ways import quest_ways
    from wotlkbuddy.questing.realm_object_spawns import object_search_points
    from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase
    monkeypatch.setattr(summon_quests, 'item_count', lambda *_, **__: 0)
    monkeypatch.setattr(op, 'replace', lambda s, **c: NS(**{**vars(s), **c}))
    way = next(w for w in quest_ways()[quest_id] if w.entry == item)
    entry, asked = way.sources[0][0], []
    state = NS(truncated=False, player=NS(guid='me', level=50, dead=False, in_combat=False), quests=(quest(quest_id),),
               resources=NS(class_token='MAGE', race_token='Scourge'), quest_completions=(),
               tracked_item_id=item, tracked_item_count=0, tracked_item_name=None)

    def work(kind):
        def do(**kw):
            asked.append((kind, kw))
            return NS(objectives_complete=True)
        return do
    with CreatureSpawnDatabase(Path('datadb/CreatureSpawns.db')) as db:
        here = next(NS(position=p, map_id=m) for m in (0, 1) for p in (
            [s.position for s in db.find(entry, m, 1)] if by == 'hunt' else
            object_search_points(db, entry, NS(position=Vec3(0, 0, 0), map_id=m), radius=30000)))
        assert fi.fetch_item(quest(quest_id), item, count, profile=EMPTY, current=here, cap=lambda: state,
                             driver=None, nav=None, db=db, pid=1, log=lambda _: None,
                             hunt=work('hunt'), pick=work('pick'))
    (kind, kw), = asked
    assert kind == by
    assert kw['capture']().quests[0].objectives[0].description == f'{way.name}: 0/{count}'
    if by == 'pick':
        assert kw['goal'].item_id == item
    else:
        assert kw['collect_items'] and kw['quest_id'] == quest_id


@pytest.mark.parametrize('entry,points', [(12818, 16), (4276, 1), (10638, 1), (5391, 22)])
def test_smart_escorts_and_those_who_only_need_guarding_have_a_place(entry, points):
    from wotlkbuddy.questing.escort import load_routes
    assert len(load_routes()[entry]) == points


def test_objects_that_hold_a_quest_item_have_a_place():
    from wotlkbuddy.questing.quest_ways import quest_ways
    with open('datadb/QuestObjectSpawns.realm.tsv', encoding='utf-8') as stream:
        placed = {int(line.split('\t')[0]) for line in stream}
    named = {e for ways in quest_ways().values() for w in ways if w.way in ('pick', 'find') for e, _ in w.sources}
    assert len(named-placed) < .03*len(named)


def test_a_look_alike_that_cannot_be_selected_does_not_hold_him():
    """Live 20261229-053000: the robot on show beside its console, for two hours."""
    world = World(quest(ISHAMUHALE), mobs=[mob(3257, 'on show')], bags={10338: 1})
    world.strike = lambda s, m: world.struck.append(m.entry)
    assert not world.run(errand(world, ISHAMUHALE))
    assert len(world.used) == 2 and len(world.struck) < 60
