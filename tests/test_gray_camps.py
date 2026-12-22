"""Sean 20261221: 'why are you pulling so many low level vilefins? they dont give
you xp' (live 20261222-014157, level 20, Vile Fins 12-13, two deaths)."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.crowd_model import Crowd
from wotlkbuddy.navigation.route_planner import camp_side_routes, plan_route

NAV = NS(find_path=lambda m, a, b: [a, b], nearest_point=lambda m, p: p)
UNDERCITY_SIDE, KEEP_GATE = Vec3(1453.7, 661.7, 46.4), Vec3(948.75, 690.69, 59.74)


# The waypoints he walked in that log, through the camp on the lake shore.
WALKED = [Vec3(x, y, 34.) for x, y in ((1453.7, 661.7), (1396.8, 654.8), (1369.7, 648.5), (1347.5, 637.8),
          (1333.6, 645.1), (1320.1, 651.7), (1306.1, 658.2), (1300.6, 660.6), (1282.7, 661.3), (1200., 676.))]


def test_the_shore_camp_is_passed_on_a_side():
    crowd = Crowd(0, 20, 'undead')
    from wotlkbuddy.navigation.route_planner import samples
    a, b = WALKED[0], WALKED[-1]
    nav = NS(nearest_point=lambda m, p: p,
             find_path=lambda m, p, q: list(WALKED) if (p, q) == (a, b) else [p, q])
    through = len(crowd.fights([p for p, _ in samples(WALKED)]))
    assert through >= 8
    assert camp_side_routes(nav, 0, a, b, crowd, WALKED)
    plan = plan_route(nav, 0, a, b, player_level=20, crowd=crowd)
    print(through, plan.via, plan.fights, [(round(p.x), round(p.y)) for p in plan.path])
    assert plan.via != 'direct' and plan.fights <= 2


def test_object_trips_ask_the_planner_and_survive_its_refusal(monkeypatch):
    from wotlkbuddy.questing import gameobject_quests as gq, planned_route
    world = NS(map_id=0, position=UNDERCITY_SIDE, z=UNDERCITY_SIDE.z)
    raw = [UNDERCITY_SIDE, KEEP_GATE]
    around = (UNDERCITY_SIDE, Vec3(1300, 600, 34), KEEP_GATE)
    sample = lambda: (NS(player=NS(in_combat=False)), world)
    monkeypatch.setattr(planned_route, 'crowd_route', lambda *a, **k: around)
    logs = []
    skirt = gq.skirt_camps(NS(), NAV, sample, logs.append)
    assert gq.object_route(NAV, world, KEEP_GATE, None, (), None, logs.append, skirt)[2] == around

    def refuse(*a, **k):
        raise OSError('mesh worker busy')
    monkeypatch.setattr(planned_route, 'crowd_route', refuse)
    assert gq.object_route(NAV, world, KEEP_GATE, None, (), None, logs.append, skirt)[2] == raw
    assert 'Route planner skipped' in logs[-1]


def test_no_watching_for_a_clean_pull_among_mobs_that_give_next_to_no_xp():
    from wotlkbuddy.questing.threat_scan import only_low
    me = NS(level=20)
    fin = lambda g, lv: NS(guid=g, level=lv, classification='normal')
    grays = [fin('a', 12), fin('b', 14)]
    assert only_low(me, grays, [(20., 'a', 1767)], [(25., 'b')])
    assert not only_low(me, [*grays, fin('c', 17)], [(20., 'a', 1767), (9., 'c', 1939)], [])
    assert not only_low(me, grays, [], [])


def test_frost_warders_get_fireball_and_fire_warders_frostbolt():
    from wotlkbuddy.combat.resistances import resisted_bolt, warded_school
    both = ['Fireball', 'Frostbolt']
    assert warded_school(1768) == 'frost'                # Quick Frost Ward
    assert resisted_bolt(1768, both) == 'Frostbolt'
    assert resisted_bolt(1889, both) == 'Frostbolt'      # Dalaran Wizard
    assert resisted_bolt(1914, both) == 'Fireball'       # Dalaran Mage: Quick Flame Ward
    assert resisted_bolt(1768, ['Frostbolt']) is None    # nothing better ready
    assert resisted_bolt(1767, both) is None             # Vile Fin Shredder


def test_the_finishing_frostbolt_does_not_go_into_a_frost_ward():
    from wotlkbuddy.combat.rotation import Ability
    from wotlkbuddy.combat.runtime import without_resisted_bolt
    ready = tuple(Ability(i, n, k, cooldown_ms=0, usable=True, in_range=True)
                  for i, n, k in ((3140, 'Fireball', '2'), (7322, 'Frostbolt', '5')))
    assert [a.name for a in without_resisted_bolt(ready, 1768)] == ['Fireball']
    assert without_resisted_bolt(ready, 1767) == ready


def test_a_nearer_hand_in_comes_before_a_far_first_aid_trainer(monkeypatch):
    from wotlkbuddy.questing import quest_batching
    from wotlkbuddy.questing.session_training import nearer_hand_in
    where = {461: 1050., 493: 400., 1358: float('inf')}
    monkeypatch.setattr(quest_batching, 'receiver_distance', lambda p, q, o: where[q])
    quest = lambda i, lv, title, done=True: NS(quest_id=i, level=lv, title=title, complete=done)
    state = NS(player=NS(level=19, guid='g'), quests=(
        quest(493, 20, 'Journey to Hillsbrad Foothills'), quest(1358, 15, 'Sample for Helbrim'),
        quest(461, 18, 'The Hidden Niche')))
    location = lambda: (state, NS(position=None))
    assert nearer_hand_in(NS(), None, location, 2229.) == 'The Hidden Niche'
    assert nearer_hand_in(NS(), None, location, 900.) is None
