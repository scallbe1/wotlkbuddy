"""Investigate the Alchemist Shop (1960): reveal, wear down and capture Rift Spawns."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.questing.capture_quests import (capture_plan_for, capture_rules, run_capture,
                                                with_capture_objectives)
from wotlkbuddy.questing.capture_quests import recorded_read_spots as recorded_rows
from wotlkbuddy.questing.profile import ObjectiveSpec, QuestSpec, Source

ROOT = Path(__file__).resolve().parents[1]
SHOP = (Vec3(1412.97, 343.78, -65.9), Vec3(1401.55, 365.92, -66.0))


@pytest.fixture(autouse=True)
def no_recorded_spots(monkeypatch):
    """The loop tests plan their own read points; the recorded ones have their own test."""
    from wotlkbuddy.questing import capture_quests
    monkeypatch.setattr(capture_quests, 'recorded_read_spots', lambda path=None: ())
    capture_quests.SHUNNED.clear()
    yield
    capture_quests.SHUNNED.clear()


def catalog():
    from wotlkbuddy.questing.realm_quest_catalog import load_realm_catalog
    return load_realm_catalog(ROOT/'datadb'/'QuestCatalog.realm.xml')


def journal(coffers=0, chest=True, scroll=True):
    return QuestRecord(1960, 16, False, 'Investigate the Alchemist Shop', (
        QuestObjective(1, coffers >= 3, 'item', f'Filled Containment Coffer: {coffers}/3'),
        QuestObjective(2, chest, 'item', f'Chest of Containment Coffers: {int(chest)}/1'),
        QuestObjective(3, scroll, 'item', f'Cantation of Manifestation: {int(scroll)}/1')))


def test_the_capture_chain_comes_from_the_realm_data():
    rule = capture_rules()[7292]
    assert (rule.target, rule.weaken_hp, rule.reveal_item, rule.capture_item,
            rule.capture_object_name, rule.result_object_name) == (
        6492, 1, 7308, 7247, 'Containment Coffer', 'Filled Containment Coffer')


def test_the_profile_gets_the_missing_capture_objective_in_journal_order():
    # Live 20261213-212047: the Mage profile lists the Cantation and the
    # Chest only; two objectives against three journal rows matched nothing.
    spec = QuestSpec(1960, 'Investigate the Alchemist Shop', (
        ObjectiveSpec('CollectItem', 7308, 1, (Source('gameobject', 105175, 'Cantation of Manifestation'),), ()),
        ObjectiveSpec('CollectItem', 7247, 1, (Source('gameobject', 105174, 'Chest of Containment Coffers'),), ())))
    from dataclasses import replace
    from wotlkbuddy.questing.profile import load_questing_profile
    base = load_questing_profile(ROOT/'src/wotlkbuddy/profiles/Horde/Starter/Tirisfal-Glades-1-12.xml')
    profile = replace(base, quests=(spec,))
    out = with_capture_objectives(profile, NS(quests=(journal(),)), catalog())
    assert [(o.kind, o.entry) for o in out.quests[0].objectives] == [
        ('CaptureItem', 7292), ('CollectItem', 7247), ('CollectItem', 7308)]


def test_the_capture_waits_for_its_tools_then_plans_at_the_spawns():
    node = catalog().records[1960]
    rules = capture_rules()
    assert capture_plan_for(journal(chest=False), node, rules, lambda e: SHOP) is None
    plan = capture_plan_for(journal(), node, rules, lambda e: SHOP)
    assert plan.required == 3 and plan.spawns == SHOP and plan.item_name == 'Filled Containment Coffer'


def test_reveal_wear_down_and_capture_three_times():
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    clock = [0.]
    world = NS(items=0, revealed=False, spawn_hp=0, log=[])
    here = NS(position=SHOP[0], map_id=0)

    def census(state, where):
        if not world.revealed or world.spawn_hp <= 0:
            return []
        return [NS(entry=6492, guid='g', health=world.spawn_hp, position=SHOP[0])]

    def use_item(item):
        world.log.append(('use', item))
        if item == 7308:
            world.revealed, world.spawn_hp = True, 370

    def strike(state, target):
        world.spawn_hp = max(1, world.spawn_hp - 200)

    def click(entry, name, near, **opts):
        world.log.append(('click', name))
        if entry == 103574:
            world.items += 1
            world.spawn_hp = 0

    def sleep(s):
        clock[0] += s
    count = run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=False)), log=lambda _: None,
                        position=lambda s: here, census=census, walk=lambda *a: None, strike=strike,
                        defend=lambda s: None, have=lambda item: world.items, use_item=use_item,
                        click_object=click, sleep=sleep, now=lambda: clock[0],
                        read_points=lambda spawns: {p: p for p in spawns})
    assert count == 3
    assert world.log[:4] == [('use', 7308), ('use', 7247), ('click', 'Containment Coffer'),
                             ('click', 'Filled Containment Coffer')]


def test_the_item_tracker_reports_where_the_item_is():
    from wotlkbuddy.live.codec import parse_payload
    import test_live
    state = parse_payload(test_live.P + b'J\t7247\t1\tChest of Containment Coffers\t1\t4\n', 1)
    assert state.tracked_item_slot == (1, 4)


def test_he_stays_with_the_nearest_group_of_spawns():
    from wotlkbuddy.questing.capture_quests import nearby_spawns
    stormwind = Vec3(-9106.64, 838.22, 105.12)
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(),
                            lambda e: SHOP + (stormwind,))
    assert nearby_spawns(plan, Vec3(1700, 100, -60)) == list(SHOP)



def test_a_stunned_creature_is_captured_while_still_in_combat():
    # Live 20261214-013113: the defence lost its target to the stunned Rift
    # Spawn and raised; the session held control and the Chest was never used.
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    clock = [0.]
    world = NS(items=0, hp=0, log=[])

    def census(state, where):
        return [NS(entry=6492, guid='g', health=world.hp, position=SHOP[0])] if world.hp > 0 else []

    def use_item(item):
        world.log.append(('use', item))
        if item == 7308:
            world.hp = 370

    def defend(state):
        world.hp = 1          # worn down; the defence loses its target
        return False

    def click(entry, name, near, **opts):
        if entry == 103574:
            world.items += 1
            world.hp = 0

    def sleep(s):
        clock[0] += s
    run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=world.hp > 0)),
                log=lambda _: None, position=lambda s: NS(position=SHOP[0], map_id=0),
                census=census, walk=lambda *a: None, strike=lambda *a: None, defend=defend,
                have=lambda item: world.items, use_item=use_item, click_object=click,
                sleep=sleep, now=lambda: clock[0],
                read_points=lambda spawns: {p: p for p in spawns})
    assert world.items == 3 and ('use', 7247) in world.log


def test_an_unseen_attacker_is_looked_for_then_revealed_then_escaped():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.capture_quests import unseen_attacker
    rule = NS(reveal_item=7308)
    done, logs = [], []
    kw = dict(rule=rule, log=logs.append, look=lambda s: done.append('look'),
              use_item=lambda i: done.append(('use', i)), flee=lambda s, spawns=(): done.append('flee'),
              sleep=lambda s: None)
    healthy = NS(player=NS(health=300, max_health=377))
    assert not unseen_attacker(healthy, tick=1, **kw)
    assert not unseen_attacker(healthy, tick=2, aoe=lambda s: done.append('aoe') or True, **kw)
    assert done == ['look', 'aoe']
    hurt = NS(player=NS(health=100, max_health=377))
    assert unseen_attacker(hurt, tick=1, **kw) is True
    assert done[-1] == 'flee'
    assert unseen_attacker(healthy, tick=4, **kw) is True  # no area spell: get away
    assert not unseen_attacker(healthy, tick=4, aoe=lambda s: True, **kw)


def test_the_escape_goes_past_the_leash_ring_by_the_shortest_route():
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.capture_session import LEASH_YARDS, flee_route
    centre = Vec3(1410, 355, -66)
    where = NS(map_id=0, position=Vec3(1415, 355, -66))

    def find_path(m, a, b):
        if b.x < centre.x:  # walls to the west: only a long way round
            return [a, Vec3(a.x, a.y + 80, a.z), b]
        return [a, b]
    nav = NS(nearest_point=lambda m, p: p, find_path=find_path)
    path = flee_route(nav, where, centre)
    assert path[-1].distance_to(centre) > LEASH_YARDS
    assert path[-1].x > centre.x


def test_no_route_out_means_none():
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.capture_session import flee_route
    nav = NS(nearest_point=lambda m, p: None, find_path=lambda m, a, b: [])
    assert flee_route(nav, NS(map_id=0, position=Vec3(0, 0, 0)), Vec3(0, 0, 0)) is None


def test_the_escape_walk_does_not_stop_for_the_fight_it_is_escaping():
    from types import SimpleNamespace as NS
    from wotlkbuddy.live.codec import PlayerRecord
    from dataclasses import fields
    from wotlkbuddy.questing.capture_session import escape_sample
    kw = {f.name: None for f in fields(PlayerRecord)}
    kw.update(in_combat=True, dead=False)
    player = PlayerRecord(**kw)
    snap = NS(player=player)
    import dataclasses
    holder = dataclasses.make_dataclass('Snap', [('player', object)], frozen=True)(player)
    got, pos = escape_sample(lambda: holder, {'position': lambda s: 'here'})()
    assert got.player.in_combat is False and pos == 'here'
    assert snap.player.in_combat is True


def test_one_reveal_per_spot_because_the_cantation_lasts_ten_minutes():
    from wotlkbuddy.questing.capture_quests import REVEAL_TRIES
    assert REVEAL_TRIES == 1


def test_he_rests_before_a_reveal_when_low():
    from wotlkbuddy.questing.capture_quests import needs_rest
    low = NS(player=NS(health=200, max_health=377), resources=NS(mana=900, max_mana=993))
    dry = NS(player=NS(health=377, max_health=377), resources=NS(mana=400, max_mana=993))
    full = NS(player=NS(health=377, max_health=377), resources=NS(mana=993, max_mana=993))
    assert needs_rest(low) and needs_rest(dry) and not needs_rest(full)


def test_the_opening_hit_falls_back_to_tab_and_reports_whether_it_landed():
    from wotlkbuddy.questing.capture_session import instant_hit
    chats, casts = [], []
    spawn = NS(entry_id=6492, dead=False, health=300)
    frames = iter([NS(combat_target=spawn, action_spells=(NS(name='Fire Blast', usable=True, cooldown_ms=0,
                                                                in_range=True, spell_id=2137),))])
    driver = NS(chat=chats.append, cast_action_spell=lambda s, i: casts.append(i))
    start = NS(combat_target=None, action_spells=())
    state, hit = instant_hit(start, None, entry=6492, cap=lambda: next(frames), driver=driver,
                             log=lambda _: None)
    assert hit and chats == ['/targetenemy'] and casts == [2137]
    nothing = NS(combat_target=None, action_spells=())
    _, hit = instant_hit(nothing, None, entry=6492, cap=lambda: nothing, driver=driver, log=lambda _: None)
    assert not hit


def test_he_reads_just_outside_a_spawn_spot_away_from_the_others():
    # Live 20261221-003158 and -004336: reads 15-50 yards off the spots
    # brought nothing; reads on a spot brought Rift Spawns.
    from wotlkbuddy.questing.capture_quests import edge_read_points, choose_spot, EDGE_YARDS
    six = tuple(Vec3(x, y, -66) for x, y in ((1412.97, 343.78), (1401.55, 365.92), (1420.45, 355.25),
                                             (1418.05, 366.82), (1402.58, 342.87), (1406.46, 355.15)))
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: six)
    reading = edge_read_points(NS(nearest_point=lambda m, p: p), 0, six)
    assert set(reading) == set(six)
    cx, cy = sum(p.x for p in six) / 6, sum(p.y for p in six) / 6
    for spot, point in reading.items():
        assert point.distance_to(spot) <= EDGE_YARDS + 2
        assert point.distance_to(Vec3(cx, cy, -66)) > spot.distance_to(Vec3(cx, cy, -66))  # outward
    # Standing on the middle spot, he still goes to a spot with fewer others near it.
    middle = Vec3(1406.46, 355.15, -66)
    logs = []
    spot = choose_spot(plan, NS(position=middle), reading, set(), log=logs.append, sleep=lambda _: None)
    assert spot != middle and 'reading beside the spawn spot' in logs[0]
    # No mesh point near the edge: he reads on the spot itself.
    assert edge_read_points(NS(nearest_point=lambda m, p: None), 0, six) == {p: p for p in six}


def test_the_capture_walk_rides_the_elevator_the_route_needs(monkeypatch):
    import wotlkbuddy.questing.elevator_ride as er
    import wotlkbuddy.live.world_travel as wt
    from wotlkbuddy.questing.capture_session import ride_on_the_way
    stop = Vec3(1556, 240, 55)
    crossing = NS(elevator=NS(entry=20655, period_ms=20000, landing=lambda a, z, m: stop),
                  approach=Vec3(1552, 240, 55))
    rides, walks = [], []
    monkeypatch.setattr(er, 'elevator_source', lambda *a, **k: crossing)
    monkeypatch.setattr(er, 'ride_elevator', lambda **kw: rides.append(kw))
    monkeypatch.setattr(wt, 'follow_world_path', lambda path, **kw: walks.append(path[-1]) or NS(stopped_reason='complete'))
    monkeypatch.setattr(wt, 'validate_nav_path', lambda raw, a, b, max_step: raw)
    where = NS(map_id=0, position=Vec3(1600, 240, 60))
    driver = NS(keyboard=object(), emergency_stop_requested=lambda: False)
    nav = NS(find_path=lambda m, a, b: [a, b], segment_clear=lambda *a: True)
    assert ride_on_the_way([where.position, SHOP[0]], where, SHOP[0], sample=None,
                           cap=lambda: NS(player=NS(guid='me')), driver=driver, nav=nav, pid=7,
                           log=lambda _: None)
    assert walks == [stop] and rides[0]['owner'] == 'me'
    monkeypatch.setattr(er, 'elevator_source', lambda *a, **k: None)
    assert not ride_on_the_way([], where, SHOP[0], sample=None, cap=None, driver=driver, nav=nav,
                               pid=7, log=lambda _: None)


def test_read_points_are_planned_for_the_town_he_is_headed_to_not_around_him(monkeypatch):
    # Live 20261220-223658: planned from the Magic Quarter, 500 y from the
    # shop: '0 of 0 spawn spots', so he read the Cantation on a spawn spot.
    from wotlkbuddy.questing import capture_session, capture_quests
    capture_session._READ_POINTS.clear()
    seen = []
    monkeypatch.setattr(capture_quests, 'edge_read_points',
                        lambda nav, m, spawns: seen.append(spawns) or {})
    stormwind = Vec3(-9106.64, 838.22, 105.12)
    plan = capture_session.reading_planner(
        nav=None, cap=lambda: None, log=lambda _: None,
        live={'position': lambda s: NS(map_id=0, position=Vec3(1813, 52, -46))})
    plan(SHOP + (stormwind,))
    assert seen == [SHOP]


def test_without_a_safe_read_point_he_does_not_read_it_among_them():
    import pytest
    from wotlkbuddy.questing.capture_quests import choose_spot, CaptureFailed
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    with pytest.raises(CaptureFailed, match='left to read the reveal item'):
        choose_spot(plan, NS(position=SHOP[0]), {}, set(), log=lambda _: None, sleep=lambda _: None)


def test_more_than_two_revealed_at_once_are_escaped_not_fought():
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    three = [NS(entry=6492, health=380, position=SHOP[0], guid=i) for i in range(3)]
    fled, fought, logs = [], [], []
    calls = iter([three, []])

    class Done(Exception):
        pass

    def census(state, where):
        try:
            return next(calls)
        except StopIteration:
            raise Done
    try:
        run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=True)), log=logs.append,
                    position=lambda s: NS(position=SHOP[0], map_id=0), census=census,
                    walk=lambda *a: None, strike=lambda *a: fought.append('strike'),
                    defend=lambda s: fought.append('defend'), have=lambda item: 0, use_item=lambda i: None,
                    click_object=lambda *a, **k: None, flee=lambda s, spawns, **k: fled.append(list(fought)),
                    sleep=lambda _: None, now=lambda: 0., read_points=lambda spawns: {p: p for p in spawns})
    except Done:
        pass
    assert fled == [[]]          # escaped before any fighting
    assert any('3 Rift Spawns revealed at once' in line for line in logs)


def test_a_read_is_not_called_empty_before_the_creature_can_arrive():
    # Live 20261221-003158: every read was called empty about 3 s after it;
    # in 20261220-223658 the revealed Rift Spawn showed up 3.3 s after it.
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    clock = [0.]
    reads, logs = [], []

    class Done(Exception):
        pass

    calls = []

    def census(state, where):
        calls.append(1)
        assert len(calls) < 500, 'the capture loop never let the read time pass'
        if reads and clock[0] - reads[0] >= 5.:
            raise Done          # it arrived: the read was not given up on before this
        return []

    def sleep(s):
        clock[0] += s
    try:
        run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=False)), log=logs.append,
                    position=lambda s: NS(position=SHOP[0], map_id=0), census=census,
                    walk=lambda *a: None, strike=lambda *a: None, defend=lambda s: None,
                    have=lambda item: 0, use_item=lambda i: reads.append(clock[0]),
                    click_object=lambda *a, **k: None, sleep=sleep, now=lambda: clock[0],
                    read_points=lambda spawns: {p: p for p in spawns})
    except Done:
        pass
    assert len(reads) == 1 and not any('appeared here' in line for line in logs)


def test_the_capture_clicks_again_until_the_filled_coffer_is_looted():
    # Live 20261221-005353: one Rift Spawn worn down, each coffer clicked
    # once, the loot window not waited for, and the capture given up.
    from wotlkbuddy.questing.capture_quests import capture_one, ObjectMissing
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    world = NS(items=0, container_clicks=0, filled_clicks=0)
    clicks, logs = [], []

    def click(entry, name, near, *, appear_seconds=3., loot=False):
        clicks.append(name)
        if entry == 122088:
            world.container_clicks += 1
            return True
        if world.container_clicks < 2:          # the first click did not take
            raise ObjectMissing('The Filled Containment Coffer did not appear')
        assert loot and appear_seconds >= 5
        world.filled_clicks += 1
        if world.filled_clicks == 2:            # the first Opening was interrupted
            world.items += 1
        return world.filled_clicks == 2

    capture_one(plan, NS(position=SHOP[0]), cap=lambda: None, log=logs.append,
                position=lambda s: NS(position=SHOP[0]), walk=lambda *a: None,
                have=lambda item: world.items, use_item=lambda i: None, click_object=click,
                sleep=lambda s: None, now=lambda: 0.)
    assert world.items == 1
    assert clicks == ['Containment Coffer', 'Filled Containment Coffer', 'Containment Coffer',
                      'Filled Containment Coffer', 'Filled Containment Coffer']
    assert any('opening the Filled Containment Coffer again' in line for line in logs)


def test_the_filled_coffer_is_looted_once_its_opening_cast_ends(monkeypatch):
    # The loot window opens about a second after the click (Opening cast).
    import wotlkbuddy.live.gameobjects as go
    import wotlkbuddy.live.world_mouse as wm
    import wotlkbuddy.questing.gameobject_quests as gq
    from wotlkbuddy.questing.capture_session import object_clicker
    coffer = NS(position=SHOP[0])
    monkeypatch.setattr(go, 'verified_visible_gameobjects', lambda s, **k: [coffer])
    monkeypatch.setattr(wm, 'world_mouse_probe_points', lambda: [(1, 1)])
    monkeypatch.setattr(gq, 'face_object', lambda s, o, **k: s)
    looted = []
    monkeypatch.setattr(gq, 'collect_object_loot', lambda s, **k: looted.append(s.sequence))
    seq = [0]

    def fresh(state, delay=.4):
        seq[0] += 1
        # The window is shown from the fifth frame after the click on.
        return NS(sequence=seq[0], mouse_world_name='Filled Containment Coffer', spell_targeting=False,
                  loot_open=seq[0] >= 7)
    clicked = []
    click = object_clicker(cap=lambda: NS(sequence=0), driver=None,
                           live={'position': lambda s: NS(position=SHOP[0])}, pid=1, fresh=fresh,
                           stop_check=lambda: None,
                           mouse=NS(move=lambda x, y: None, right_click=lambda: clicked.append(1)),
                           log=lambda _: None)
    assert click(103574, 'Filled Containment Coffer', SHOP[0], loot=True) is True
    assert clicked == [1] and looted == [7]


def test_an_unseen_attacker_he_cannot_hurt_is_left_after_two_looks():
    # Live 20261221-005353: an area spell was offered but none was on the
    # bar, so he kept looking from 90% to 27% health and died leaving.
    from wotlkbuddy.questing.capture_quests import unseen_attacker
    done = []
    kw = dict(rule=NS(reveal_item=7308), log=lambda _: None, look=lambda s: done.append('look'),
              use_item=lambda i: None, flee=lambda s, spawns=(): done.append('flee'),
              sleep=lambda s: None, aoe=lambda s: False)
    healthy = NS(player=NS(health=264, max_health=292))
    assert not unseen_attacker(healthy, tick=1, **kw)
    assert not unseen_attacker(healthy, tick=2, **kw)
    assert unseen_attacker(healthy, tick=3, **kw) is True and done == ['look', 'flee']
    assert unseen_attacker(NS(player=NS(health=140, max_health=292)), tick=1, **kw) is True


def test_recorded_spots_are_read_first_and_bad_ones_never():
    from wotlkbuddy.questing import capture_quests
    from wotlkbuddy.questing.capture_quests import choose_spot, edge_read_points, recorded_reading, shun
    records = recorded_rows()
    capture_quests.recorded_read_spots = lambda path=None: records   # undone by the fixture
    six = tuple(Vec3(x, y, -66) for x, y in ((1412.97, 343.78), (1401.55, 365.92), (1420.45, 355.25),
                                             (1418.05, 366.82), (1402.58, 342.87), (1406.46, 355.15)))
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: six)
    reading = recorded_reading(plan.rule, edge_read_points(NS(nearest_point=lambda m, p: p), 0, six),
                               records)
    # The two spots that brought only unseen attackers are gone; the two that
    # worked read from exactly where he stood.
    assert Vec3(1420.45, 355.25, -66) not in reading and Vec3(1401.55, 365.92, -66) not in reading
    assert reading[six[0]] == Vec3(1413.66, 340.86, -65.46)
    assert reading[six[4]] == Vec3(1400.96, 340.34, -65.91)
    # From the middle spot he goes to a recorded spot first, not the nearest.
    logs = []
    spot = choose_spot(plan, NS(position=six[5]), reading, set(), log=logs.append, sleep=lambda _: None)
    assert spot in (six[0], six[4]) and 'recorded spot that works' in logs[0]
    # A spot that brought an unseen attacker this session is not read again.
    shun(plan.rule, six[5], set(), logs.append)
    assert 'not reading there again this session' in logs[-1]
    for _ in range(6):
        assert choose_spot(plan, NS(position=six[5]), reading, set(), log=logs.append,
                           sleep=lambda _: None) != six[5]
