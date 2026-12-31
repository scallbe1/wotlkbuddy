"""Herbalism and Alchemy: the row, what to brew, what to learn, and the herb trip."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.professions import catalog, craft, gather, reach
from wotlkbuddy.professions.catalog import (BRIARTHORN, BRUISEWEED, EMPTY_VIAL, HEALING, LEADED_VIAL, LESSER,
                                            MINOR, PEACEBLOOM, ROW_ITEMS, SILVERLEAF, Professions)
from wotlkbuddy.professions.telemetry import parse_row, with_professions


def row(herb=1, herb_cap=75, alchemy=1, alchemy_cap=75, free=0, recipes=1, **held):
    names = dict(silver=SILVERLEAF, peace=PEACEBLOOM, briar=BRIARTHORN, bruise=BRUISEWEED, empty=EMPTY_VIAL,
                 leaded=LEADED_VIAL, minor=118, lesser=858, healing=929)
    return Professions(herb, herb_cap, alchemy, alchemy_cap, free, True, recipes,
                       {**dict.fromkeys(ROW_ITEMS, 0), **{names[k]: v for k, v in held.items()}})


def state(r, *, money=50000, combat=False, dead=False, slots=10, level=24):
    return NS(player=NS(guid='g', name='A', level=level, in_combat=combat, dead=dead, max_health=458),
              professions=r, truncated=False, quests=(), hearth=None, merchant_open=False, trainer_open=False,
              loot_open=False, dialog=None, resources=NS(free_bag_slots=slots, money_copper=money, race_token='Scourge'))


def driver(**extra):
    d = NS(sent=[], emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True, on_aggro=lambda s: s, **extra)
    d.chat = d.sent.append
    return d


def test_row_round_trip_and_bad_rows_never_stop_a_run():
    good = 'PR\t54\t75\t12\t75\t1\t0\t3\t'+'\t'.join(str(n) for n in range(14))
    parsed = parse_row(good)
    assert (parsed.herbalism, parsed.alchemy_cap, parsed.free_slots) == (54, 75, 1)
    assert parsed.held[PEACEBLOOM] == 0 and parsed.held[SILVERLEAF] == 1 and parsed.held[1710] == 13
    assert parsed.knows(1) and parsed.knows(2) and not parsed.knows(3)
    assert parsed.teleports == -1 and parse_row(good+'\t4\t2').teleports == 2 and parse_row(good+'\t4\t2').held[17031] == 4
    for bad in ('PR\t1', good.replace('54', 'x'), good+'\t1', good.replace('54', '-4')):
        assert parse_row(bad) is None
    import dataclasses
    frame = dataclasses.make_dataclass('F', [('professions', object, None)])
    decode = with_professions(lambda data, seq: frame() if b'PR' not in data else 1/0)
    assert decode(b'A\t1\nPR\tjunk\n', 1).professions is None
    assert decode(f'A\t1\n{good}\n'.encode(), 1).professions == parsed


def test_the_commands_are_allowed_and_nothing_near_them():
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    keys = NS(_tap=lambda *a, **k: None)
    for good in ('/wbtbrew open', '/wbtbrew close', '/wbtbrew 1 20', '/wbtbrew 4 9', '/wbtbuyvials 3371 2393 9',
                 '/wbtpriority herbs 40', '/wbtpriority brewing unknown'):
        KeyboardQuestInput.chat(keys, good)
    for bad in ('/wbtbrew 5 1', '/wbtbrew 1 21', '/wbtbrew 1 0', '/wbtbuyvials 3857 2393 1', '/wbtbuyvials 3371 2393 0'):
        with pytest.raises(ValueError):
            KeyboardQuestInput.chat(keys, bad)


def test_every_spot_is_a_known_herb_on_the_map():
    spots = catalog.herb_spots()
    assert len(spots) > 600 and all(s.entry in catalog.HERB_BY_ENTRY for s in spots)
    assert {s.zone for s in spots if s.map_id == 1} >= {'Ashenvale', 'Stonetalon', 'The Barrens', 'Thousand Needles'}


def test_sixty_odd_minors_bring_alchemy_to_healing_potion():
    assert 60 <= catalog.minors_to_brew(row()) <= 75
    assert catalog.minors_to_brew(row(alchemy=110)) == 0
    assert catalog.minors_to_brew(row(alchemy=68, minor=68)) < 8


def test_best_potion_first_and_briarthorn_is_kept_for_it():
    s = state(None)
    assert craft.next_brew(row(silver=9, peace=7, empty=20), s) == (MINOR, 7)
    assert craft.next_brew(row(silver=9, peace=7), s) is None                      # no vials
    full = dict(briar=10, bruise=4, leaded=20, minor=30, silver=3, peace=3, empty=5)
    assert craft.next_brew(row(alchemy=112, recipes=7, **full), s) == (HEALING, 4)
    assert craft.next_brew(row(alchemy=112, recipes=7, **{**full, 'leaded': 0}), s) == (LESSER, 6)
    assert craft.next_brew(row(alchemy=60, recipes=3, briar=5, minor=30), s) == (LESSER, 5)
    assert craft.next_brew(row(alchemy=130, recipes=7, silver=9, peace=9, empty=9), s) is None


def test_lessons_by_skill_level_and_purse():
    def names(r, level=24, money=50000):
        return [what for _, what, _ in craft.lessons(r, level, money)]
    new = row(herb=0, herb_cap=0, alchemy=0, alchemy_cap=0, recipes=-1)
    assert names(new._replace(free_slots=2)) == ['Apprentice Herbalism', 'Apprentice Alchemy']
    assert names(new._replace(free_slots=1)) == []            # one without the other brews nothing
    assert names(new._replace(free_slots=2), money=5) == []
    assert names(row(herb=54, alchemy=70)) == ['Herbalism up to 150', 'Alchemy up to 150', 'Lesser Healing Potion']
    assert names(row(alchemy=112, alchemy_cap=150, recipes=3)) == ['Healing Potion']
    assert names(row(alchemy=112, alchemy_cap=150, recipes=3), money=300) == []
    assert names(row(alchemy=126, alchemy_cap=150, recipes=7), level=19) == []


def trainers(r, skip=()):
    """Trainer chosen from the middle of the Undercity Apothecarium."""
    places = {11044: (1403, 426, -80), 4609: (1400, 384, -66), 4611: (1408, 414, -85), 2391: (-9, -905, 57),
              2132: (2265, 347, 36), 4614: (1560, 355, -62), 2390: (21, -925, 57)}
    db = NS(find=lambda entry, m, k: [NS(position=Vec3(*places[entry]))] if entry in places else [])
    found = craft.trainer_for(craft.lessons(r, 24, 50000), r, skip, spawns=db,
                              world=NS(position=Vec3(1401, 390, -66), map_id=0))
    return found and found[0].name


def test_a_beginner_goes_to_a_trainer_who_takes_beginners():
    """Live 20261225-015134: Doctor Marsh offers nothing below Alchemy 50, and the whole herb trip was dropped."""
    new = row(alchemy=0, alchemy_cap=0, free=1, recipes=-1)
    assert trainers(new) == 'Doctor Martin Felben'
    assert trainers(new, skip={11044}) == 'Carolai Anise'
    assert trainers(new, skip={11044, 2132}) == 'Serge Hinott'
    assert trainers(row(alchemy=56, alchemy_cap=75)) == 'Doctor Marsh'
    assert trainers(row(alchemy=112, alchemy_cap=150, recipes=3)) == 'Doctor Marsh'
    assert trainers(row(alchemy=126, alchemy_cap=150, recipes=7)) == 'Doctor Herbert Halsey'


def test_a_trainer_that_fails_is_skipped_and_the_next_one_is_tried():
    r = row(alchemy=0, alchemy_cap=0, free=1, recipes=-1)
    live, called, logs = dict(row=r), [], []
    where = {11044: 0, 2132: 900, 2391: 2500}
    db = NS(find=lambda entry, m, k: [NS(position=Vec3(where[entry], 0, 0))] if entry in where else [])

    def visit(npc_id, npc_name, service, **kw):
        called.append(npc_name)
        if npc_id == 11044:
            raise LiveControlError('expected one trainer gossip service; observed []')
        service(None)

    def train(**kw):
        live['row'] = row(alchemy=1, free=0)
    cap = lambda: state(live['row'])
    town = craft.Town(cap=cap, driver=driver(), location=lambda: (cap(), NS(position=Vec3(0, 0, 0), map_id=0)), pid=1,
                      nav=None, db=db, log=logs.append, visit=visit, train=train)
    craft_brew, craft.brew_at_safe_stop = craft.brew_at_safe_stop, lambda s, **k: s
    try:
        assert town.errands() is True
    finally:
        craft.brew_at_safe_stop = craft_brew
    assert called == ['Doctor Martin Felben', 'Carolai Anise'] and 'not going back for 30 minutes' in logs[1]


def test_trainer_list_is_filtered_to_the_two_skills_and_healing():
    for yes in ('Apprentice Herbalist', 'Journeyman Alchemist', 'Lesser Healing Potion', 'Healing Potion'):
        assert craft.lesson_filter(yes, '')
    for no in ('Swim Speed Potion', 'Elixir of Wisdom', 'Blackmouth Oil', 'Lesser Mana Potion'):
        assert not craft.lesson_filter(no, '')


def test_herbs_and_vials_are_not_sold_while_he_brews():
    keep = lambda i, r: craft.reagent_sale_allowed(NS(item_id=i), r)
    assert keep(BRIARTHORN, row()) is False and keep(EMPTY_VIAL, row()) is False
    assert keep(2449, row()) is None                                                # Earthroot brews nothing here
    assert keep(BRIARTHORN, row(alchemy=0, free=0)) is None and keep(BRIARTHORN, None) is None
    assert keep(SILVERLEAF, row(alchemy=130, recipes=7)) is None


def test_a_minor_potion_is_no_reason_to_fight_two():
    from wotlkbuddy.questing.potion_procurement import inventory_counts
    bags = lambda *items: NS(truncated=False, player=NS(level=24, max_health=458), potion_inventory=NS(
        bag_complete=True, uses_mana=False, stacks=[NS(item=i, quantity=5, level=1) for i in items]))
    assert inventory_counts(bags(118)) == {'health': 0}
    assert inventory_counts(bags(118, 858)) == {'health': 5}


class Alchemist:
    """The client's Alchemy window: one potion per telemetry frame."""

    def __init__(self, r, stop_after=None):
        self.row, self.queue, self.seq, self.stop_after = r._replace(window_open=False), None, 0, stop_after
        self.driver = driver()
        self.driver.chat = self.chat
        self.commands = []

    def chat(self, command):
        self.commands.append(command)
        if command == '/wbtbrew open':
            self.row = self.row._replace(window_open=True, recipes=max(1, self.row.recipes))
        elif command.startswith('/wbtbrew ') and command[9].isdigit():
            n, count = map(int, command.split()[1:])
            self.queue = [catalog.POTIONS[n-1]]*count

    def capture(self):
        self.seq += 1
        if self.queue and (self.stop_after is None or self.seq < self.stop_after):
            potion, counts = self.queue.pop(), dict(self.row.held)
            for i in potion.reagents:
                counts[i] -= 1
            counts[potion.item] += 1
            self.row = self.row._replace(held=counts, alchemy=self.row.alchemy+1)
        return state(self.row)


def brew(a, **kw):
    clock = iter(range(10000))
    return craft.brew(state(a.row), capture=a.capture, driver=a.driver, log=lambda s: None,
                      sleep=lambda s: None, now=lambda: next(clock), **kw)


def test_brews_in_batches_until_the_herbs_run_out_and_closes_the_window():
    a = Alchemist(row(silver=30, peace=26, empty=40))
    assert brew(a).professions.held[118] == 26
    assert [c for c in a.commands if c[9].isdigit()] == ['/wbtbrew 1 20', '/wbtbrew 1 6']
    assert a.commands[-1] == '/wbtbrew close'


def test_a_stalled_brew_ends_and_nothing_to_brew_opens_nothing():
    a = Alchemist(row(silver=30, peace=30, empty=40), stop_after=5)
    brew(a)
    assert sum(c == '/wbtbrew 1 20' for c in a.commands) <= 2 and a.commands[-1] == '/wbtbrew close'
    idle = Alchemist(row())
    brew(idle)
    assert idle.commands == []
    brew(idle, look=True)          # after a trainer: see the new recipe
    assert idle.commands == ['/wbtbrew open', '/wbtbrew close']


class Field:
    """Herbs on the real spots; walking and picking always succeed unless told otherwise."""

    def __init__(self, r, monkeypatch, up=lambda i: True, walk=None):
        self.row, self.picked, self.logs, self.gone, self.clock = r, [], [], set(), 0.
        self.position = Vec3(2250, 885, 49)
        self.driver, self.up, self.combat = driver(), up, False
        monkeypatch.setattr('wotlkbuddy.navigation.crowd_model.Crowd.blocked', lambda self, pts: [])
        self.g = gather.Gatherer(profile=None, cap=self.cap, driver=self.driver, location=self.location, pid=1,
            nav=None, db=None, log=self.logs.append, now=lambda: self.clock, observe=self.observe,
            deliver=self.deliver, go=walk or self.go)

    def cap(self):
        return state(self.row, combat=self.combat)

    def location(self):
        return self.cap(), NS(position=self.position, map_id=0)

    def go(self, point):
        self.clock += point.distance_to(self.position)/7
        self.position = point

    def observe(self, s):
        return tuple(NS(guid=i, entry=spot.entry, position=spot.position)
                     for i, spot in enumerate(catalog.herb_spots())
                     if i not in self.gone and self.up(i) and spot.position.distance_to(self.position) < 90)

    def deliver(self, node, herb):
        self.go(node.position)
        self.clock += 8
        self.gone.add(node.guid)
        self.picked.append(herb.name)
        counts = dict(self.row.held)
        counts[herb.item] = counts.get(herb.item, 0)+2
        self.row = self.row._replace(held=counts, herbalism=min(self.row.herbalism_cap, self.row.herbalism+1))

    def trip(self, town=lambda: False, done=lambda s: None):
        return gather.run_trip(self.g, NS(errands=town), state=self.cap(), rest=lambda s: s, done=done,
                               now=lambda: self.clock)


def test_trip_picks_what_the_potions_need_and_yields_each_ten_minutes(monkeypatch):
    f = Field(row(), monkeypatch)
    assert f.trip() is True
    assert 600 <= f.clock < 720 and {'Silverleaf', 'Peacebloom'} <= set(f.picked)
    assert f.row.held[SILVERLEAF] >= 20


def test_trip_ends_with_a_stack_of_briarthorn_and_is_remembered(monkeypatch, tmp_path):
    # Potions he already had are not the ones Alchemy needs (live 20261225-043841).
    f = Field(row(herb=72, herb_cap=150, alchemy=70, alchemy_cap=150, recipes=3, minor=66, lesser=30), monkeypatch)
    f.position = Vec3(474, 1534, 132)
    f.row.held[BRIARTHORN] = 19
    monkeypatch.setattr(gather, 'brew_at_safe_stop', lambda s, **k: s)
    assert not gather.trip_done(f.cap(), tmp_path)
    old = gather.trip_file(f.cap(), tmp_path)
    old.write_text('{"trip_done": true}')      # the trip that ended without Briarthorn
    assert not gather.trip_done(f.cap(), tmp_path)
    assert f.trip(done=lambda s: gather.note_trip_done(s, tmp_path)) is False
    assert f.row.held[BRIARTHORN] >= 20 and gather.trip_done(f.cap(), tmp_path)


def test_enough_low_herbs_go_to_town_before_anything_else(monkeypatch):
    f = Field(row(herb=54, silver=70, peace=70), monkeypatch)
    calls = []

    def town():
        calls.append(1)
        f.row = row(herb=54, herb_cap=150, alchemy=70, alchemy_cap=150, recipes=3, minor=70)
        return True
    f.trip(town)
    assert len(calls) == 1 and 'Mageroyal' in {catalog.HERB_BY_ENTRY[s.entry].name for s in catalog.herb_spots()}
    assert f.picked


def test_walled_in_he_stops_trying_after_five_herbs(monkeypatch):
    def nowhere(*a):
        raise LiveControlError('no path')
    f = Field(row(), monkeypatch, up=lambda i: False, walk=nowhere)
    assert f.trip() is False
    assert sum('given up' in line for line in f.logs) == 5


def test_a_fight_is_fought_and_the_herb_tried_again(monkeypatch):
    f = Field(row(), monkeypatch)
    fought, plain = [], f.g.deliver

    def attacked(node, herb):
        if not fought:
            f.combat = True
            raise LiveControlError('combat started')
        plain(node, herb)

    def fight(s):
        fought.append(1)
        f.combat = False
        return s
    f.g.deliver, f.driver.on_aggro = attacked, fight
    f.trip()
    assert fought == [1] and f.picked and not any('given up' in line for line in f.logs)


def test_death_and_a_lost_window_end_the_errand():
    dead = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    with pytest.raises(LiveControlError):
        craft.settle_fight(LiveControlError('x'), capture=lambda: state(row(), dead=True), driver=dead)
    with pytest.raises(LiveControlError):
        craft.settle_fight(LiveControlError('x'), capture=lambda: state(row()),
                           driver=NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: False))


def test_on_the_way_only_close_herbs_with_nobody_there(monkeypatch):
    f = Field(row(), monkeypatch)
    f.g.short_walk = lambda *a: True
    f.position = next(s.position for s in catalog.herb_spots() if s.entry == 1617)
    strong = NS(level=33, rank=0, entry=1, name='Ogre', reaction='hostile', faction=0, creature_type=7, health=900)
    monkeypatch.setattr('wotlkbuddy.live.world_position.passive_creature', lambda m, race_token=None: False)
    monkeypatch.setattr('wotlkbuddy.live.world_position.observed_race_token', lambda s: 'Scourge')
    monkeypatch.setattr('wotlkbuddy.questing.elite_avoidance.unwinnable_enemy', lambda p, m: m.level > 28)
    for foes, why in (((strong,), 'too strong'), ((NS(level=20),)*2, '2 enemies')):
        f.g.told.clear()
        f.driver.creatures_near = lambda s, p, r, foes=foes: foes
        f.g.on_the_way(f.cap())
        f.g.on_the_way(f.cap())
        assert not f.picked and why in f.logs[-1]
        assert len({line for line in f.logs if why in line}) == sum(why in line for line in f.logs), 'each herb once'
    f.driver.creatures_near = lambda s, p, r: ()
    f.g.on_the_way(f.cap())
    assert 1 <= len(f.picked) <= 3


def test_picking_waits_for_the_herb_to_reach_the_bags():
    frames = [state(row()), state(row()), state(row(herb=2, silver=2))]
    for n, s in enumerate(frames):
        s.sequence, s.loot_count = n, None
    feed = iter(frames[1:])
    herb = catalog.HERB_BY_ITEM[SILVERLEAF]
    logs = []
    reach.gathered(herb, initial=frames[0], capture=lambda: next(feed), driver=driver(), log=logs.append,
                   pause=lambda s: None)
    assert 'picked 2 Silverleaf' in logs[0] and '1->2' in logs[0]


def phase(monkeypatch, r, **args):
    logs, calls = [], []
    monkeypatch.setattr(gather, 'run_trip', lambda *a, **k: calls.append('trip') or True)
    monkeypatch.setattr(gather, 'trip_done', lambda s: False)
    monkeypatch.setattr(gather.Town, 'errands', lambda self, reach=None: calls.append(('town', reach)))
    monkeypatch.setattr(gather.Gatherer, 'on_the_way', lambda self, s: calls.append('beside') or s)
    monkeypatch.setattr('wotlkbuddy.questing.quest_batching.ready_receivers', lambda *a: args.pop('ready', {}))
    s = state(r)
    d = driver(set_priority_status=lambda *a, **k: None)
    out = gather.profession_phase(NS(only=args.pop('only', 'objectives'), _hunt_memory={}), profile=None, cap=lambda: s,
        driver=d, location=lambda: (s, NS(position=Vec3(0, 0, 0), map_id=0)), pid=1, nav=None, db=None, log=logs.append)
    return out, calls, logs


def test_the_phase_learns_first_then_goes_on_the_trip(monkeypatch):
    out, calls, _ = phase(monkeypatch, row(herb=0, alchemy=0, free=2, recipes=-1))
    assert out is True and calls == [('town', None), 'trip']


def test_the_phase_stands_aside_when_it_should(monkeypatch):
    assert phase(monkeypatch, row(), only='quests')[:2] == (False, [])
    out, calls, logs = phase(monkeypatch, row(herb=0, alchemy=0, free=1, recipes=-1))
    assert out is False and not calls and 'no room' in logs[0]
    out, calls, logs = phase(monkeypatch, None)
    assert out is False and 'install-addon' in logs[0]
    out, calls, logs = phase(monkeypatch, row(), ready={1: ('Souvenirs', Vec3(50, 0, 0))})
    assert out is False and not calls and 'Souvenirs' in logs[0]


def test_after_the_trip_he_only_picks_what_is_beside_him(monkeypatch):
    s = state(row(herb=80, herb_cap=150))
    calls = []
    monkeypatch.setattr(gather, 'trip_done', lambda st: True)
    monkeypatch.setattr(gather, 'brew_at_safe_stop', lambda st, **k: st)
    monkeypatch.setattr(gather.Town, 'errands', lambda self, reach=None: calls.append(reach))
    monkeypatch.setattr(gather.Gatherer, 'on_the_way', lambda self, st: calls.append('beside') or st)
    monkeypatch.setattr(gather.Gatherer, 'around_here', lambda self, st, rest: calls.append('around') or st)
    d = driver()
    assert gather.profession_phase(NS(only='objectives'), profile=None, cap=lambda: s, driver=d, location=None,
                                   pid=1, nav=None, db=None, log=print) is False
    assert calls == [200., 'beside', 'around'] and callable(d.pick_herbs) and callable(d.look_for_herbs)


def test_a_herb_is_picked_through_the_real_object_click(monkeypatch):
    """Walk up, find 'Silverleaf' under the cursor twice, right-click, loot, count it."""
    from wotlkbuddy.questing import gameobject_quests
    spot, world = Vec3(100, 100, 10), NS(position=Vec3(140, 100, 10), map_id=0, x=140, y=100, z=10)
    live = dict(seq=0, where=world, cursor=None, clicked=0, row=row(), loot=None)

    class Mouse:
        def __init__(self, *, pid):
            pass

        def move(self, x, y):
            live['cursor'] = (x, y)

        def right_click(self):
            live['clicked'], live['loot'] = live['seq'], 1

    def cap():
        live['seq'] += 1
        s = state(live['row'])
        s.sequence, s.spell_targeting, s.dialog, s.ui_error = live['seq'], False, NS(kind='none'), None
        s.mouse_world_name = 'Silverleaf' if live['cursor'] == (.5, .66) else ''
        s.loot_open = bool(live['clicked'] and live['seq'] > live['clicked']+4 and live['loot'])
        s.loot_count = live['loot'] if s.loot_open else None
        return s

    def chat(command):
        assert command == '/run LootSlot(1)'
        live.update(loot=None, row=row(herb=2, silver=3))

    def walk(s, point, **kw):
        live['where'] = NS(position=point, map_id=0, x=point.x, y=point.y, z=point.z)
        return cap()
    monkeypatch.setattr(gameobject_quests, 'navigate_object_destination', walk)
    monkeypatch.setattr('wotlkbuddy.live.world_mouse.WorldObjectMouse', Mouse)
    monkeypatch.setattr('wotlkbuddy.live.world_position.verified_live_position', lambda s, pid: (pid, live['where']))
    monkeypatch.setattr('wotlkbuddy.questing.object_rewards.sleep', lambda s: None)
    monkeypatch.setattr(reach.gathered, '__kwdefaults__', {**reach.gathered.__kwdefaults__, 'pause': lambda s: None})
    d, logs = driver(), []
    d.chat = chat
    node = NS(guid=7, entry=1617, position=spot)
    other = NS(guid=8, entry=1617, position=Vec3(105, 100, 10))
    reach.pick_object(node, catalog.HERB_BY_ENTRY[1617], profile=None, cap=cap, driver=d, nav=None, db=None,
                      pid=1, log=logs.append, observe=lambda s: (node, other))
    assert any('picked 3 Silverleaf; 3 in the bags; Herbalism 1->2' in line for line in logs)


def test_he_gathers_even_before_he_finds_an_alchemy_trainer(monkeypatch):
    f = Field(row(alchemy=0, alchemy_cap=0, free=1, recipes=-1), monkeypatch)
    assert f.trip() is True and f.row.held[SILVERLEAF] >= 20


def test_herbs_come_back_after_five_minutes_in_tirisfal_and_fifteen_elsewhere():
    assert {(s.zone == 'Tirisfal', s.respawn) for s in catalog.herb_spots() if s.map_id == 0} == {(True, 300), (False, 900)}


def test_briarthorn_is_picked_where_nothing_can_hurt_him(monkeypatch):
    """Live 20261225: 5 in 42 minutes and 8 potions among Hillsbrad's level 20-26 bears and cats."""
    f = Field(row(herb=73, herb_cap=150, alchemy=81, alchemy_cap=150, recipes=3), monkeypatch)
    f.position = Vec3(-200, -1300, 90)                       # among the bears, spots all round him
    index, spot = f.g.next_spot(*f.g.location(), {BRIARTHORN})
    assert spot.zone == 'Silverpine'
    f.position = spot.position
    f.g.empty[index] = f.clock
    f.clock = 600.
    assert f.g.next_spot(*f.g.location(), {BRIARTHORN})[0] != index      # not back after ten minutes
    # With every quiet spot looked at, Hillsbrad is better than nothing.
    for i, s in enumerate(catalog.herb_spots()):
        if s.zone == 'Silverpine':
            f.g.empty[i] = f.clock
    assert f.g.next_spot(*f.g.location(), {BRIARTHORN})[1].zone == 'Hillsbrad'


def test_harmless_enemies_at_a_herb_do_not_count(monkeypatch):
    """Live 20261227-211933: the herb check asked for creatures and was given places; the run ended."""
    from wotlkbuddy.live.world_position import NearbyCreature
    f = Field(row(), monkeypatch)
    here = Vec3(0, 0, 0)
    tame = [NearbyCreature(str(n), 3280+n, here, 300, 14, 12) for n in range(4)]
    f.driver.creatures_near = lambda s, p, r: tuple(tame)
    s = f.cap()
    assert f.g.company(s, NS(position=here)) is None
    tame[:] = [m.__class__(m.guid, m.entry, here, 300, 14, 24) for m in tame[:2]]
    assert f.g.company(s, NS(position=here)) == '2 enemies stand there'


def test_only_the_first_stack_of_a_herb_is_kept():
    """The operator 20261229: 'sell extra stacks of herbs, we have tons of briarthorn'."""
    bags = [NS(item_id=BRIARTHORN, quantity=n) for n in (9, 20, 20)]+[NS(item_id=BRUISEWEED, quantity=7), NS(item_id=LEADED_VIAL, quantity=20)]
    extra = craft.extra_herbs(bags, row(alchemy=150))
    assert [id(i) in extra for i in bags] == [True, False, True, False, False]
    assert craft.extra_herbs(bags, None) == set()


def test_vials_up_on_a_pillar_are_not_something_he_comes_past():
    """Live 20261230-174404: 156 yards off and 130 up; he used his Hearthstone to buy them."""
    here = NS(position=Vec3(0, 0, 0), map_id=1)
    ways = {'round': [Vec3(0, 0, 0), Vec3(0, 300, 0), Vec3(150, 0, 0)], 'straight': [Vec3(0, 0, 0), Vec3(150, 0, 0)], 'none': []}
    far = {name: craft.Town(cap=None, driver=driver(), location=lambda: (None, here), pid=1, db=None, log=None,
                            nav=NS(find_path=lambda m, a, b, way=way: way)).too_far(Vec3(150, 0, 0), 200.)
           for name, way in ways.items()}
    assert far == {'round': True, 'straight': False, 'none': True}


def recipe_scene(monkeypatch, *, alchemy, learns=True):
    from types import SimpleNamespace as NS
    monkeypatch.setattr(craft, 'KNOWN_RECIPES', set())
    monkeypatch.setattr(craft, 'quiet', lambda state, driver: True)
    bag, typed, said = [NS(item_id=2553, bag=1, slot=3)], [], []

    def state():
        return NS(merchant_items=tuple(bag), inventory_sale_scan=True, professions=NS(alchemy=alchemy, free_slots=0))

    def chat(command):
        typed.append(command)
        if learns:
            bag.clear()
    craft.learn_recipes(state(), capture=state, driver=NS(chat=chat), log=said.append, sleep=lambda _: None)
    return typed, said, craft.reagent_sale_allowed(NS(item_id=2553), NS(alchemy=alchemy, free_slots=0))


def test_a_recipe_is_kept_until_he_can_learn_it(monkeypatch):
    """The operator 20261230, Recipe: Elixir of Minor Agility (Alchemy 50): 'he should keep that and learn it when he can'."""
    assert recipe_scene(monkeypatch, alchemy=5) == ([], [], False)
    typed, said, _ = recipe_scene(monkeypatch, alchemy=50)
    assert typed == ['/use 1 3'] and said == ['Alchemy: learned Recipe: Elixir of Minor Agility']


def test_a_recipe_he_knows_already_may_be_sold(monkeypatch):
    typed, said, kept = recipe_scene(monkeypatch, alchemy=60, learns=False)
    assert typed == ['/use 1 3'] and 'may be sold' in said[0] and kept is None


def test_without_alchemy_and_no_room_for_it_a_recipe_is_sold():
    from types import SimpleNamespace as NS
    assert craft.reagent_sale_allowed(NS(item_id=2553), NS(alchemy=0, free_slots=0)) is None
    assert craft.reagent_sale_allowed(NS(item_id=2553), NS(alchemy=0, free_slots=2)) is False
