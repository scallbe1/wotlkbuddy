"""Investigate the Alchemist Shop (1960): reveal, wear down and capture Rift Spawns."""
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import QuestObjective, QuestRecord
from wotlkbuddy.questing.capture_quests import (capture_plan_for, capture_rules, run_capture,
                                                with_capture_objectives)
from wotlkbuddy.questing.profile import ObjectiveSpec, QuestSpec, Source

ROOT = Path(__file__).resolve().parents[1]
SHOP = (Vec3(1412.97, 343.78, -65.9), Vec3(1401.55, 365.92, -66.0))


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

    def click(entry, name, near):
        world.log.append(('click', name))
        if entry == 103574:
            world.items += 1
            world.spawn_hp = 0

    def sleep(s):
        clock[0] += s
    count = run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=False)), log=lambda _: None,
                        position=lambda s: here, census=census, walk=lambda *a: None, strike=strike,
                        defend=lambda s: None, have=lambda item: world.items, use_item=use_item,
                        click_object=click, sleep=sleep, now=lambda: clock[0])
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

    def click(entry, name, near):
        if entry == 103574:
            world.items += 1
            world.hp = 0

    def sleep(s):
        clock[0] += s
    run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=world.hp > 0)),
                log=lambda _: None, position=lambda s: NS(position=SHOP[0], map_id=0),
                census=census, walk=lambda *a: None, strike=lambda *a: None, defend=defend,
                have=lambda item: world.items, use_item=use_item, click_object=click,
                sleep=sleep, now=lambda: clock[0])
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
    assert not unseen_attacker(healthy, tick=2, **kw)
    assert done == ['look', ('use', 7308)]
    hurt = NS(player=NS(health=150, max_health=377))
    assert unseen_attacker(hurt, tick=1, **kw) is True
    assert done[-1] == 'flee'
    assert unseen_attacker(healthy, tick=4, **kw) is True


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


def test_after_a_reveal_he_draws_the_attacker_out_once_before_fighting():
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    clock = [0.]
    world = NS(items=0, hp=0, combat=False, drags=[], log=[])
    here = NS(position=SHOP[0], map_id=0)

    def census(state, where):
        return [NS(entry=6492, guid='g', health=world.hp, position=SHOP[0])] if world.hp > 0 else []

    def use_item(item):
        if item == 7308:
            world.hp, world.combat = 370, True

    def flee(state, spawns=(), nova=True, opener=None, draw_entry=None):
        world.drags.append((nova, opener.guid if opener else None))

    def defend(state):
        world.hp = 1
        world.combat = False

    def click(entry, name, near):
        if entry == 103574:
            world.items += 1
            world.hp = 0

    def sleep(s):
        clock[0] += s
    run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=world.combat, health=300, max_health=377)),
                log=lambda _: None, position=lambda s: here, census=census, walk=lambda *a: None,
                strike=lambda *a: None, defend=defend, have=lambda item: world.items, use_item=use_item,
                click_object=click, flee=flee, sleep=sleep, now=lambda: clock[0])
    assert world.drags[0] == (False, 'g')
    assert len(world.drags) == 3  # once per reveal, never a Frost Nova


def test_he_rests_before_a_reveal_when_low():
    from wotlkbuddy.questing.capture_quests import needs_rest
    low = NS(player=NS(health=200, max_health=377), resources=NS(mana=900, max_mana=993))
    dry = NS(player=NS(health=377, max_health=377), resources=NS(mana=400, max_mana=993))
    full = NS(player=NS(health=377, max_health=377), resources=NS(mana=993, max_mana=993))
    assert needs_rest(low) and needs_rest(dry) and not needs_rest(full)


def test_the_draw_out_waits_for_the_revealed_creature_to_show():
    plan = capture_plan_for(journal(), catalog().records[1960], capture_rules(), lambda e: SHOP)
    clock = [0.]
    world = NS(items=0, hp=0, combat=False, shown_at=None, drags=[])
    here = NS(position=SHOP[0], map_id=0)

    def census(state, where):
        visible = world.hp > 0 and world.shown_at is not None and clock[0] >= world.shown_at
        return [NS(entry=6492, guid='g', health=world.hp, position=SHOP[0])] if visible else []

    def use_item(item):
        if item == 7308:
            world.hp, world.combat, world.shown_at = 370, True, clock[0] + 1.5

    def flee(state, spawns=(), nova=True, opener=None, draw_entry=None):
        world.drags.append(opener.guid if opener else None)
        world.hp, world.combat = 1, False

    def click(entry, name, near):
        if entry == 103574:
            world.items += 1
            world.hp = 0

    def sleep(s):
        clock[0] += s
    run_capture(plan, cap=lambda: NS(player=NS(dead=False, in_combat=world.combat, health=377, max_health=377)),
                log=lambda _: None, position=lambda s: here, census=census, walk=lambda *a: None,
                strike=lambda *a: None, defend=lambda s: None, have=lambda item: world.items,
                use_item=use_item, click_object=click, flee=flee, sleep=sleep, now=lambda: clock[0])
    assert world.drags and all(d == 'g' for d in world.drags)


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
