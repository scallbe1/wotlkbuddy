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


def test_a_hand_in_set_aside_is_no_goal_to_finish_first():
    st = NS(player=NS(guid='me', level=25), quests=(NS(quest_id=235, title='The Ashenvale Hunt', complete=True),))
    goal = {'quest_id': 235, 'kind': 'hand-in', 'level': 25, 'announced': set()}
    args = NS(_goal_memory={'me': dict(goal)}, _delivery_deferrals={})
    assert goal_commitment.errand_waits(args, st, 'Walking to other quest givers')
    assert stuck_exit.set_aside(st, 235, args._delivery_deferrals, lambda _: None, __import__('time').monotonic)
    assert not goal_commitment.errand_waits(args, st, 'Walking to other quest givers')
