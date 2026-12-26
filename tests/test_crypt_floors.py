"""Live 20261218-205950: twenty minutes at the Agamand crypt door, then a death to a target switch."""
from time import monotonic
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing import isolation
from wotlkbuddy.questing.isolation import apart, forecast, isolated_choice, note_positions, wanderer
from wotlkbuddy.questing.patrol_hold import blockers, camp_plan, not_yet_in_reach
from wotlkbuddy.questing.defense import back_on_wounded

DOOR = Vec3(3028., 674., 90.4)          # top of the crypt stairs


def ancestor(guid, x, y, z, entry=1530, name='Rotting Ancestor'):
    return Enemy(guid, entry, name, Vec3(x, y, z), 10, 'normal', 222)


BELOW = [ancestor('b1', 3035., 655., 75.4), ancestor('b2', 3045., 655., 75.4),   # one floor down
         ancestor('b3', 3042., 666., 58.2), ancestor('b4', 3033., 687., 66.7)]   # two and three down
DOOR_PAIR = [ancestor('w1', 3008., 669., 90.4, 1534, 'Wailing Ancestor'),
             ancestor('w2', 3011., 673., 90.5, 1534, 'Wailing Ancestor')]
PLAYER = NS(level=13, health=222, max_health=222, in_combat=False)


def driver(wandering=(), moving=()):
    old = monotonic() - 30
    sightings = {g: (old, Vec3(0, 0, 0), True, 6.) for g in wandering}
    sightings.update({g: (monotonic(), Vec3(0, 0, 0), True) for g in moving})
    return NS(guard_routes={}, stationary_guards=set(), active_quest_entries=(1658,),
              camp_sightings=sightings)


def test_floors_of_a_crypt_are_apart_but_a_hillside_is_not():
    assert apart(DOOR, BELOW[0].position)              # 15 down, 20 across
    assert apart(DOOR, BELOW[2].position)
    assert not apart(DOOR, Vec3(3048., 674., 82.))      # 8 up a 20-yard slope
    assert not apart(Vec3(3000., -540., 120.), Vec3(3020., -548., 126.))


def test_ancestors_on_the_floors_below_do_not_join_or_block():
    d = driver(wandering=[m.guid for m in BELOW + DOOR_PAIR])
    everyone = BELOW + DOOR_PAIR
    fight = forecast(DOOR_PAIR[0], everyone, DOOR, player=PLAYER, driver=d, map_id=0)
    assert fight.count == 2                              # the pair at the door, nothing below
    pick = isolated_choice(everyone, DOOR, player=PLAYER, driver=d, map_id=0)
    assert pick is not None and pick.chosen.guid in ('w1', 'w2')
    ahead = [Vec3(3020., 672., 90.4), Vec3(3015., 671., 90.4)]
    assert {m.guid for m in blockers(d, NS(player=PLAYER), everyone, DOOR, ahead)} <= {'w1', 'w2'}
    plan = camp_plan(d, NS(player=PLAYER), everyone, DOOR, 0)
    assert '4 on another floor' in plan and 'guard (wanders 5y)' in plan      # what the realm says of them


def test_a_wanderer_is_a_guard_but_a_new_mover_is_still_a_patrol():
    d = driver(wandering=('w1',), moving=('w2',))
    assert wanderer(d, DOOR_PAIR[0]) == 6. and not isolation.is_patrol(d, 0, DOOR_PAIR[0])
    assert wanderer(d, DOOR_PAIR[1]) is None
    assert not isolation.is_patrol(d, 0, DOOR_PAIR[1])      # the realm knows it for a wanderer at once
    astray = ancestor('w2', 3000., 300., 90.)               # nobody of that name lives there
    assert isolation.is_patrol(d, 0, astray)


def test_straying_past_the_wander_limit_makes_a_patrol_for_good():
    d = driver()
    m = ancestor('p', 3000., 600., 90.)
    clock = iter((0., 9., 10.)).__next__
    note_positions(d, [m], now=clock)
    note_positions(d, [ancestor('p', 3020., 600., 90.)], now=clock)
    assert d.camp_sightings['p'][3] == 20.
    assert wanderer(d, m, now=lambda: 30.) is None


def test_out_of_range_or_another_floor_takes_the_next_safe_step():
    logs, d = [], driver()
    look = lambda mobs, here, ahead: not_yet_in_reach(NS(player=PLAYER), d, mobs, mobs, here, ahead, 0, logs.append)
    neophyte = Enemy('n', 1539, 'Scarlet Neophyte', Vec3(34., 0., 0.), 10, 'normal', 186)
    assert look([neophyte], Vec3(0., 0., 0.), [Vec3(8., 0., 0.)])
    assert 'cannot be pulled from here' in logs[0]
    pair = [neophyte, Enemy('m', 1539, 'Scarlet Neophyte', Vec3(36., 2., 0.), 25, 'normal', 900)]
    assert not look(pair, Vec3(0., 0., 0.), [Vec3(22., 0., 0.)])
    close = Enemy('c', 1539, 'Scarlet Neophyte', Vec3(30., 0., 0.), 10, 'normal', 186)
    assert not look([close], Vec3(0., 0., 0.), [Vec3(5., 0., 0.)])
    assert look(BELOW[:1], DOOR, [Vec3(3020., 672., 90.4)])


def frame(target, entry, health, dead=False):
    return NS(player=NS(target_guid=target, in_combat=True),
              combat_target=NS(entry_id=entry, health=health, dead=dead), target_auras=())


def test_a_lost_wounded_target_is_taken_back_with_last_target():
    sent, logs = [], []
    d = NS(chat=sent.append, linked_fight=None)
    after = back_on_wounded(frame('soldier', 1523, 166), driver=d, log=logs.append,
                            fresh=lambda s: frame('ancestor', 1530, 106), guid='ancestor', entry=1530)
    assert sent == ['/targetlasttarget'] and after.player.target_guid == 'ancestor'
    assert 'back on 1530' in logs[0]


def test_a_killed_target_is_not_brought_back():
    sent = []
    d = NS(chat=sent.append, linked_fight=None)
    back_on_wounded(frame('ancestor', 1530, 0, dead=True), driver=d, log=print,
                    fresh=lambda s: s, guid='ancestor', entry=1530)
    assert sent == []


def test_a_failed_opener_names_the_clients_own_error():
    from wotlkbuddy.questing.threat_scan import client_said
    after = NS(ui_error=(12, 'g', 'Target not in line of sight'))
    assert client_said(after, (11, 'g', 'Out of range')) == '; client error: "Target not in line of sight"'
    assert client_said(after, (12, 'g', 'Target not in line of sight')) == ''
    assert client_said(NS(ui_error=None), None) == ''
