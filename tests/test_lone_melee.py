"""Live 20261226-220547: one level 28 Wildthorn Lurker (melee) stood between him, 25, and Splintertree Post."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import goal_commitment, stuck_exit
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.elite_avoidance import unwinnable_enemy
from wotlkbuddy.questing.fight_verdict import decide

WHERE = NS(position=Vec3(2093.7, -3514.3, 68.4), map_id=1)
LURKER, FIREBRAND, BEAR = 3821, 3725, 2351


def foe(guid='a', entry=LURKER, level=28, x=2080., rank='normal'):
    return Enemy(guid, entry, 'Enemy', Vec3(x, -3498., 70.), level, rank, 900)


def state(health=1., mana=1.):
    return NS(player=NS(level=25, health=int(495*health), max_health=495, in_combat=False),
              resources=NS(mana=int(1491*mana), max_mana=1491))


def verdict(st, *mobs):
    return decide(st, mobs[0], mobs, WHERE, NS(guard_routes={}, stationary_guards=set()))


def test_alone_and_rested_he_takes_it():
    assert verdict(state(), foe()).kind == 'take'
    assert verdict(state(health=.8), foe()).kind == 'rest'


def test_not_two_of_them_nor_a_caster_an_elite_or_one_higher_still():
    assert verdict(state(), foe(), foe('b', x=2083.)).kind != 'take'
    player = state().player
    assert not unwinnable_enemy(player, foe())
    assert unwinnable_enemy(player, foe(entry=FIREBRAND)) and unwinnable_enemy(player, foe(entry=999999))
    assert unwinnable_enemy(player, foe(level=29)) and unwinnable_enemy(player, foe(rank='rareelite'))


def test_seen_from_afar_its_rank_comes_from_the_realm():
    """Live 20261226-224132: the client had not told the rank yet, so he turned back at it again."""
    from wotlkbuddy.questing.isolation import isolated_choice
    lurker, player = foe(rank='unknown'), state().player
    assert not unwinnable_enemy(player, lurker)
    assert isolated_choice([lurker], WHERE.position, player=player, map_id=1,
                           driver=NS(guard_routes={}, stationary_guards=set())).chosen is lurker
    assert unwinnable_enemy(player, foe(rank='unknown', entry=FIREBRAND))
    assert unwinnable_enemy(NS(level=26, max_health=495), foe(entry=2447, rank='unknown', level=29))   # Narillasanz, rare elite


def test_out_of_range_he_steps_up_to_a_fight_he_takes_and_to_no_other():
    """Live 20261226-225639: 39 yards off, and one step on it would notice him, so he never moved."""
    from wotlkbuddy.questing.patrol_hold import not_yet_in_reach
    here, step, said = Vec3(2099.85, -3529.19, 63.55), Vec3(2086.5, -3507., 73.), []
    lurker = foe(rank='unknown')
    look = lambda st, *mobs: not_yet_in_reach(st, NS(guard_routes={}, stationary_guards=set()), mobs, mobs, here,
                                              [step], 1, said.append)
    assert look(state(), lurker) and 'ready for the 1 who may notice' in said[0]
    assert not look(state(health=.7), lurker)
    assert not look(state(), lurker, foe('b', x=2083.)) and not look(state(), foe(entry=FIREBRAND))


def test_he_walks_up_and_pulls_it_however_far_apart_the_waypoints_are():
    from itertools import count
    from wotlkbuddy.questing.patrol_hold import camp_boundary
    near, other = (Enemy(g, LURKER, 'Wildthorn Lurker', Vec3(*p), 28, 'unknown', 900)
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
        assert d.camp_pull_pending == 'a' and at(walked).distance_to(near.position) > 21    # before it notices him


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
