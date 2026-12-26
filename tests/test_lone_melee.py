"""Lone enemies in his way (live 20261226, the Wildthorn Lurkers before Splintertree Post), and the hand-in behind them."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import goal_commitment, stuck_exit
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
from wotlkbuddy.questing.fight_verdict import decide

WHERE = NS(position=Vec3(2093.7, -3514.3, 68.4), map_id=1)
LURKER = 3821


def foe(guid='a', entry=LURKER, level=27, x=2080., rank='normal'):
    return Enemy(guid, entry, 'Enemy', Vec3(x, -3498., 70.), level, rank, 900)


def state(health=1., mana=1.):
    return NS(player=NS(level=25, health=int(495*health), max_health=495, in_combat=False),
              resources=NS(mana=int(1491*mana), max_mana=1491))


def verdict(st, *mobs):
    return decide(st, mobs[0], mobs, WHERE, NS(guard_routes={}, stationary_guards=set()))


def test_alone_and_rested_he_takes_it():
    assert verdict(state(), foe()).kind == 'take'
    assert verdict(state(health=.65), foe()).kind == 'rest'


def test_not_two_of_them_nor_one_three_levels_up():
    assert verdict(state(), foe(), foe('b', x=2083.)).kind != 'take'
    player = state().player
    assert not unwinnable_enemy(player, foe())
    # Three levels up, melee: 3 won of 17 over all runs, so it is left alone.
    assert unwinnable_enemy(player, foe(level=28)) and unwinnable_enemy(player, foe(rank='rareelite', level=28))


def test_out_of_range_he_steps_up_to_a_fight_he_takes_and_to_no_other():
    """Live 20261226-225639: 39 yards off, and one step on it would notice him, so he never moved."""
    from wotlkbuddy.questing.patrol_hold import not_yet_in_reach
    here, step, said = Vec3(2099.85, -3529.19, 63.55), Vec3(2086.5, -3507., 73.), []
    lurker = foe(rank='unknown')
    look = lambda st, *mobs: not_yet_in_reach(st, NS(guard_routes={}, stationary_guards=set()), mobs, mobs, here,
                                              [step], 1, said.append)
    assert look(state(), lurker) and 'ready for the 1 who may notice' in said[0]
    assert not look(state(health=.65), lurker)
    assert not look(state(), lurker, foe('b', x=2083.)) and not look(state(), foe(level=28))


def test_he_walks_up_and_pulls_it_however_far_apart_the_waypoints_are():
    from itertools import count
    from wotlkbuddy.questing.patrol_hold import camp_boundary
    near, other = (Enemy(g, LURKER, 'Wildthorn Lurker', Vec3(*p), 27, 'unknown', 900)
                   for g, p in (('a', (2080., -3498., 76.)), ('b', (2147., -3530., 49.))))
    start, end = Vec3(2099.85, -3529.19, 63.55), Vec3(2084., -3503., 76.)
    at = lambda yards: Vec3(*(getattr(start, k)+(getattr(end, k)-getattr(start, k))*yards/start.distance_to(end) for k in 'xyz'))
    for apart in (4, 12, 18, 22):
        d, walked = NS(guard_routes={}, stationary_guards=set(), camp_pull_pending=None), 0
        d.awareness = NS(survey=lambda s, w, probe=False: (s, (near, other), ()))
        while d.camp_pull_pending is None and walked < 30:
            ticks = count(0, .5)
            camp_boundary(state(), driver=d, player_position=NS(position=at(walked), map_id=1), fresh=lambda s, _: s,
                          path_ahead=[at(y) for y in range(walked+apart, 60, apart)], log=lambda _: None, now=lambda: next(ticks))
            walked += min(apart, 14) if d.camp_pull_pending is None else 0
        assert d.camp_pull_pending == 'a' and at(walked).distance_to(near.position) > 20    # before it notices him


def test_with_its_hand_in_set_aside_he_looks_for_quests_far_off():
    from wotlkbuddy.questing.crossing import workable
    st = NS(player=NS(level=25), quests=(NS(quest_id=235, complete=True),))
    profile = NS(quests=(), steps=(NS(kind='turnin', quest_id=235),))
    assert workable(profile, st) and not workable(profile, st, waiting=(235,))


def test_a_hand_in_set_aside_is_no_goal_to_finish_first():
    st = NS(player=NS(guid='me', level=25), quests=(NS(quest_id=235, title='The Ashenvale Hunt', complete=True),))
    goal = {'quest_id': 235, 'kind': 'hand-in', 'level': 25, 'announced': set()}
    args = NS(_goal_memory={'me': dict(goal)}, _delivery_deferrals={})
    assert goal_commitment.errand_waits(args, st, 'Walking to other quest givers')
    assert stuck_exit.set_aside(st, 235, args._delivery_deferrals, lambda _: None, __import__('time').monotonic)
    assert not goal_commitment.errand_waits(args, st, 'Walking to other quest givers')
